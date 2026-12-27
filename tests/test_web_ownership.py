"""Offline couch API guarantees. All device, subprocess and routing work is substituted."""
import http.client
import json
import threading
import time
import unittest
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from fixer import web
from fixer.discover import FirmwareReport

TOKEN = 'x' * 48

class WebContract(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.git = stack.enter_context(patch.object(web, 'get_local_commit', return_value='fixture'))
        self.route = stack.enter_context(patch.object(web,'get_lan_ip',return_value='127.0.0.1'))
        self.state = web.MoBoxWebState()
        stack.enter_context(patch.object(web, 'STATE',self.state))
        self.adb = Mock(serial='fixture:5555')
        self.fw = FirmwareReport(model='TV fixture', product='fixture', sdk='28')
        self.adb.shell.return_value = ''
        self.adb.shell_ok.return_value = True
        self.inspect = stack.enter_context(patch.object(web, 'inspect_firmware',return_value=self.fw))
        self.factory = stack.enter_context(patch.object(web, 'Adb', return_value=self.adb))
        self.factory.devices.return_value = []
        self.server = ThreadingHTTPServer(('127.0.0.1',0),web.MoBoxHTTPHandler)
        self.server.session_token = TOKEN
        self.server.lan_ip = '127.0.0.1'
        self.server.allowed_hosts = {'127.0.0.1:%s'%self.server.server_port}
        t=threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval':0.01}, daemon=True)
        t.start()
        self.addCleanup(t.join,1)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self,path='/api/status',verb='GET',body=None,token=TOKEN,**headers):
        if token is not None: headers['Authorization']='Bearer '+token
        if body is not None: headers.setdefault('Content-Type','application/json')
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=2)
        try:
            c.request(verb,path,json.dumps(body) if body is not None else None,headers)
            r=c.getresponse()
            raw=r.read()
            return r.status,json.loads(raw) if raw else {}
        finally:c.close()

    def select_fixture(self):
        self.state.adb,self.state.fw=self.adb,self.fw
        self.state.last_refresh=time.time()

    def test_idle_status_does_not_open_a_device(self):
        code,state=self.call()
        self.assertEqual(code,200)
        self.factory.assert_not_called()
        self.assertFalse(state['connected'])

    def test_reads_dont_spawn_or_query_the_device(self):
        self.select_fixture()
        self.git.reset_mock()
        self.route.reset_mock()
        for _ in range(10):
            self.assertEqual(self.call()[0],200)
        self.adb.shell.assert_not_called()
        self.git.assert_not_called()
        self.route.assert_not_called()

    def test_status_is_private(self):
        self.assertEqual(self.call(token=None)[0],401)
        self.factory.assert_not_called()

    def test_unknown_host_rejected_before_status(self):
        self.assertEqual(self.call(Host='unrecognized.invalid')[0],403)
        self.factory.assert_not_called()

    def test_cross_origin_denied_even_with_token(self):
        self.assertEqual(self.call(Origin='http://elsewhere.invalid')[0],403)
        self.factory.assert_not_called()

    def test_empty_type_on_setup_is_not_user_intent(self):
        self.assertEqual(self.call('/api/simple-setup','POST')[0],415)
        self.factory.assert_not_called()

    def test_scan_not_triggered_by_get_query(self):
        self.assertEqual(self.call('/api/status?scan=1')[0],405)
        self.factory.assert_not_called()

    def test_action_requires_current_selection(self):
        self.select_fixture()
        code,out=self.call('/api/action','POST',{'kind':'key','key':'OK','serial':'previous-selection'})
        self.assertEqual(code,409)
        self.adb.shell_ok.assert_not_called()

    def test_non_object_and_non_integer_handled(self):
        self.assertEqual(self.call('/api/action','POST',[])[0],400)
        self.select_fixture()
        self.assertEqual(self.call('/api/action','POST',dict(kind='set_volume',level='wrong',serial=self.adb.serial))[0],400)
        self.adb.set_media_volume.assert_not_called()

    def test_unrecognized_package_not_an_action(self):
        self.select_fixture()
        self.assertEqual(self.call('/api/action','POST',dict(kind='toggle_package',package='not.in.catalog',disable=True,serial=self.adb.serial))[0],400)
        self.adb.disable.assert_not_called()

    def test_concurrent_change_does_not_reserve_or_run_twice(self):
        self.select_fixture()
        entered,release=threading.Event(),threading.Event()
        def waiting(cmd):
            entered.set()
            release.wait(1)
            return True
        self.adb.shell_ok.side_effect=waiting
        data=dict(kind='key',key='OK',serial=self.adb.serial)
        t=threading.Thread(target=self.call,args=('/api/action','POST',data))
        t.start()
        try:
            self.assertTrue(entered.wait(.5))
            self.assertEqual(self.call('/api/action','POST',data)[0],409)
        finally:
            release.set()
            t.join()
        self.assertEqual(self.adb.shell_ok.call_count,1)

    def test_failed_install_is_not_a_completed_job(self):
        self.select_fixture()
        with patch.object(web, 'Fixer', wraps=web.Fixer) as fixer:
            fixer.return_value.do_install.return_value=[web.Result(False,'refused')]
            code,out=self.call('/api/action','POST',dict(kind='install_app',app='matvt',serial=self.adb.serial))
            self.assertIn(code,(200,202))
            deadline=time.monotonic()+1
            while self.state.busy and time.monotonic()<deadline: time.sleep(.005)
            progress=self.call('/api/progress')[1]
            self.assertIs(progress.get('ok'), False)
            self.assertNotIn('Installed',progress['label'])
            fixer.return_value.do_enable_matvt.assert_not_called()

    def test_quiesce_never_stops_a_busy_job(self):
        self.state.operation.acquire()
        try:
            self.assertEqual(self.call('/api/quiesce','POST',{})[0],409)
        finally:
            self.state.operation.release()
        self.select_fixture()
        self.assertEqual(self.call('/api/action','POST',dict(kind='key',key='OK',serial=self.adb.serial))[0],200)

    def test_quiesce_then_restart_has_no_gap_for_new_jobs(self):
        self.select_fixture()
        for _ in range(2):
            self.assertEqual(self.call('/api/quiesce','POST',{})[0],200)
        code, result=self.call('/api/action','POST',dict(kind='key',key='OK',serial=self.adb.serial))
        self.assertEqual(code,409)
        self.adb.shell_ok.assert_not_called()
        self.assertTrue(self.call('/api/status')[1]['connected'])


    def test_quiesce_is_not_a_phone_sharing_permission(self):
        # Actual socket stays on loopback; model the second listener's interface metadata.
        with patch.object(self.server,'server_address',('private-interface-fixture',self.server.server_port)):
            self.assertEqual(self.call('/api/quiesce','POST',{})[0],403)
        self.assertFalse(self.state.draining)


class DeviceOwnership(unittest.TestCase):
    def test_disconnected_device_command_is_not_replayed(self):
        import subprocess
        from fixer.adb import Adb
        a = Adb(binary='/nonexistent-fixture',serial='selected-fixture')
        returned = subprocess.CompletedProcess([],1,stdout=b'',stderr=b'device offline')
        with patch('fixer.adb.subprocess.run',return_value=returned) as runner, patch('fixer.adb.time.sleep'):
            self.assertFalse(a.shell_ok('fixture action'))
        self.assertEqual(runner.call_count,1)

    def test_nonzero_command_is_not_success_even_with_stdout(self):
        from fixer.adb import Adb
        a=Adb(binary='/nonexistent-fixture')
        with patch.object(a,'run',return_value=(5,'queued','offline')):
            self.assertFalse(a.shell_ok('fixture action'))

    def test_refresh_failure_clears_previous_target(self):
        state=web.MoBoxWebState()
        state.adb=Mock(serial='old')
        state.fw=FirmwareReport(model='TV')
        with self.assertRaises(web.AdbError): state.inspect_selected(Mock(shell=Mock(return_value='')))
        self.assertIsNone(state.to_dict()['serial'])
        self.assertFalse(state.to_dict()['connected'])

    def test_fresh_valid_observation_matches_exact_target(self):
        state=web.MoBoxWebState()
        adb=Mock(serial='fixture')
        adb.shell.side_effect=['feature:android.software.leanback\n','package:unit.fixture.app\n']
        with patch.object(web,'inspect_firmware',return_value=FirmwareReport(model='Fixture',sdk='28')):
            state.inspect_selected(adb)
        self.assertTrue(state.to_dict()['connected'])
        self.assertEqual(state.to_dict()['serial'],'fixture')

    def test_ambiguous_already_paired_list_does_not_pick_a_device(self):
        from fixer.adb import Device
        state=web.MoBoxWebState()
        with patch.object(web,'Adb') as cls, patch.object(web,'inspect_firmware') as read:
            cls.devices.return_value=[Device('one','device','MIBOX4'),Device('two','device','MIBOX4')]
            with self.assertRaises(web.AdbError):state.connect_selected()
            read.assert_not_called()
            self.assertFalse(state.to_dict()['connected'])

    def test_failed_wake_confirmation_is_not_ready(self):
        state=web.MoBoxWebState()
        adb=Mock(serial='fixture')
        fw=FirmwareReport(model='TV',sdk='28',wake_guard_running=False)
        with patch.object(web,'STATE',state), patch.object(web,'Fixer') as factory:
            factory.return_value.do_tune.return_value=[web.Result(True,'accepted')]
            with patch.object(state,'inspect_selected',side_effect=lambda a: setattr(state,'fw',fw)):
                self.assertFalse(web.MoBoxHTTPHandler.action(adb,'tv_wake_fix',{}).ok)

    def test_default_server_uses_exact_loopback_not_fallback_or_lan_probe(self):
        with patch.object(web,'get_lan_ip') as route:
            srv,port=web.start_background_server(0,token=TOKEN)
            try:
                self.assertEqual(srv.server_address,('127.0.0.1',port))
                with self.assertRaises(OSError): web.start_background_server(port,token=TOKEN)
            finally: srv.shutdown(); srv.server_close()
            route.assert_not_called()

    def test_progress_retention_is_bounded_by_entries_and_line_width(self):
        state=web.MoBoxWebState()
        for i in range(600): state.log('%d '%i + 'a'*4000)
        self.assertEqual(len(state.logs),250)
        recent=state.progress()['logs']
        self.assertEqual(len(recent),60)
        self.assertTrue(recent[-1].startswith('599 '))
        self.assertEqual(max(map(len,recent)),2048)

    def test_only_the_wake_services_own_foreground_flag_counts(self):
        from fixer.adb import Adb
        adb=Adb(binary='/nonexistent-fixture')
        wake='  * ServiceRecord{abc u0 com.morad.mobox/.KeepAwakeService}'
        other='  * ServiceRecord{def u0 com.morad.mobox/.PointerService}'
        with patch.object(adb,'shell',return_value=wake+'\n    isForeground=false\n'+other+'\n    isForeground=true\n'):
            self.assertFalse(adb.is_keep_awake_running())
        with patch.object(adb,'shell',return_value=other+'\n    isForeground=false\n'+wake+'\n    isForeground=true\n'):
            self.assertTrue(adb.is_keep_awake_running())

    def test_failed_launch_with_empty_stdout_is_not_reported_as_open(self):
        from fixer.adb import Adb
        adb=Adb(binary='/nonexistent-fixture')
        with patch.object(adb,'run',return_value=(5,'','not available')):
            self.assertFalse(adb.launch('fixture/.Player'))
