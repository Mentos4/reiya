import base64
import importlib.util
import io
import json
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / 'reiya_terminal.py'
spec = importlib.util.spec_from_file_location('reiya_enhanced', MODULE_PATH)
reiya = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reiya)


class EnhancementTests(unittest.TestCase):
    def test_version_and_preset(self):
        self.assertRegex(reiya.BUILD_VERSION, r'^v\d+\.\d+\.\d+-REI-REJOIN$')
        self.assertIn(('Anime Dice', '113290951185459'), reiya.PRESET_GAMES)
        self.assertIn(('Ride a Pet', '124216119978534'), reiya.PRESET_GAMES)

    def test_config_validation(self):
        clean = reiya.validate_config({
            'check_interval': -5,
            'retry_count': '500',
            'launch_grace': 1,
            'game_method': 'broken',
            'graphics_preset': 'Ultra',
            'selected_packages': ['com.roblox.client', 'bad;command', 'com.roblox.client'],
            'rejoin_interval': 1,
            'ram_refresh_interval': 30,
            'system_ram_refresh_interval': 5,
            'ram_limit_mb': 1024,
        })
        self.assertEqual(clean['check_interval'], 1)
        self.assertEqual(clean['retry_count'], 100)
        self.assertEqual(clean['launch_grace'], 5)
        self.assertEqual(clean['game_method'], 'all')
        self.assertEqual(clean['graphics_preset'], 'Lowest')
        self.assertEqual(clean['selected_packages'], ['com.roblox.client'])
        self.assertNotIn('rejoin_interval', clean)
        self.assertNotIn('ram_refresh_interval', clean)
        self.assertNotIn('system_ram_refresh_interval', clean)
        self.assertNotIn('ram_limit_mb', clean)
        # the retired v6.8.96 90s Unknown wait is migrated to an immediate rejoin
        self.assertEqual(reiya.validate_config({'unknown_stall_seconds': 90})['unknown_stall_seconds'], 0)
        self.assertEqual(reiya.validate_config({'unknown_stall_seconds': 30})['unknown_stall_seconds'], 30)

    def test_system_ram_prefers_proc_meminfo_and_falls_back_to_dumpsys(self):
        old_usage, old_time = reiya._last_ram_usage, reiya._last_ram_time
        try:
            reiya._last_ram_usage, reiya._last_ram_time = (0.0, 0.0), 0.0
            meminfo = 'MemTotal:       4194304 kB\nMemAvailable:   1048576 kB\n'
            with mock.patch.object(reiya, '_read_proc_file', return_value=meminfo) as proc_read, \
                 mock.patch.object(reiya, 'run_cmd') as run_cmd:
                self.assertEqual(reiya.get_ram_usage(), (3.0, 4.0))
                # Cached within RAM_CACHE_TTL
                self.assertEqual(reiya.get_ram_usage(), (3.0, 4.0))
            self.assertEqual(proc_read.call_count, 1)
            run_cmd.assert_not_called()

            # Expire cache and simulate /proc/meminfo unavailable -> dumpsys fallback
            reiya._last_ram_time = 0.0
            dumpsys_out = subprocess.CompletedProcess(
                'dumpsys', 0, 'Total RAM: 4,194,304K\nFree RAM: 2,097,152K\nUsed RAM: 2,097,152K\n', ''
            )
            with mock.patch.object(reiya, '_read_proc_file', return_value=None), \
                 mock.patch.object(reiya, 'run_cmd', return_value=dumpsys_out) as run_cmd:
                self.assertEqual(reiya.get_ram_usage(), (2.0, 4.0))
            self.assertEqual(run_cmd.call_count, 1)
        finally:
            reiya._last_ram_usage, reiya._last_ram_time = old_usage, old_time

    def test_atomic_config_and_backup_recovery(self):
        old_path, old_config = reiya.CONFIG_FILE, reiya.config
        try:
            with tempfile.TemporaryDirectory() as td:
                reiya.CONFIG_FILE = str(Path(td) / 'config.json')
                reiya.config = {'check_interval': 9, 'selected_packages': ['com.roblox.client']}
                reiya.save_config()
                reiya.config['check_interval'] = 11
                reiya.save_config()
                Path(reiya.CONFIG_FILE).write_text('{broken', encoding='utf-8')
                loaded = reiya.load_config()
                self.assertEqual(loaded['check_interval'], 9)
                self.assertFalse(Path(reiya.CONFIG_FILE + '.tmp').exists())
        finally:
            reiya.CONFIG_FILE, reiya.config = old_path, old_config

    def test_screen_size_prefers_active_override(self):
        old_cache = reiya._screen_size_cache
        try:
            reiya._screen_size_cache = None
            output = subprocess.CompletedProcess(
                'wm size', 0, 'Physical size: 1080x1920\nOverride size: 1844x920\n', ''
            )
            with mock.patch.object(reiya, 'run_cmd', return_value=output):
                self.assertEqual(reiya.get_screen_size(), (1844, 920))
        finally:
            reiya._screen_size_cache = old_cache

    def test_window_slots_bottom_right_then_top_right_leftward(self):
        slots = reiya.window_slots(4, 1920, 1080, 102)
        self.assertEqual(len(slots), 4)
        # Window 1 is bottom-right, Window 2 is above it in the same column
        self.assertEqual(slots[0][0], slots[1][0])
        self.assertGreater(slots[0][1], slots[1][1])
        # Window 3 is in the next column to the left, bottom slot
        self.assertLess(slots[2][0], slots[0][0])
        self.assertEqual(slots[2][0], slots[3][0])
        self.assertGreater(slots[2][1], slots[3][1])

    def test_window_slot_ok_allows_maximized_and_flags_clamped(self):
        old_screen, old_title = reiya._screen_size_cache, reiya._title_bar_px
        try:
            reiya._screen_size_cache = (1920, 1080)
            reiya._title_bar_px = 102
            pkgs = ['free.nokaA', 'free.nokaB']
            expected = reiya.package_slot('free.nokaA', pkgs)
            with mock.patch.object(reiya, 'read_window_rect', return_value=expected):
                self.assertTrue(reiya.window_slot_ok('free.nokaA', pkgs))
            # Maximized window is left alone
            with mock.patch.object(reiya, 'read_window_rect', return_value=(0, 48, 1920, 980)):
                self.assertTrue(reiya.window_slot_ok('free.nokaA', pkgs))
            # Clamped/misplaced window is flagged
            with mock.patch.object(reiya, 'read_window_rect', return_value=(100, 100, expected[2], expected[3])):
                self.assertFalse(reiya.window_slot_ok('free.nokaA', pkgs))
        finally:
            reiya._screen_size_cache, reiya._title_bar_px = old_screen, old_title

    def test_set_window_prefs_uses_echo_base64_for_vu_compat(self):
        orig_xml = (
            '<map>'
            '<int name="app_cloner_current_window_left" value="0" />'
            '<int name="app_cloner_current_window_top" value="0" />'
            '<int name="app_cloner_current_window_right" value="100" />'
            '<int name="app_cloner_current_window_bottom" value="100" />'
            '</map>'
        )
        written_xml = {}

        def fake_run(cmd, timeout=5, input_text=None):
            self.assertIsNone(input_text)
            if 'cat ' in cmd:
                return subprocess.CompletedProcess(cmd, 0, written_xml.get('xml', orig_xml), '')
            if 'base64 -d' in cmd:
                self.assertIn('echo ', cmd)
                b64 = cmd.split('echo ', 1)[1].split(' | base64 -d', 1)[0]
                written_xml['xml'] = base64.b64decode(b64).decode('utf-8')
                return subprocess.CompletedProcess(cmd, 0, '', '')
            return subprocess.CompletedProcess(cmd, 1, '', '')

        with mock.patch.object(reiya, 'run_cmd', side_effect=fake_run):
            self.assertTrue(reiya.set_window_prefs('free.nokaA', (1200, 500, 600, 420)))
        self.assertIn('app_cloner_current_window_left" value="1200"', written_xml['xml'])
        self.assertIn('app_cloner_current_window_right" value="1800"', written_xml['xml'])

    def test_classify_log_events_handles_states_and_teleport_teardown(self):
        # Normal join
        events = [
            '2026-12-16T00:00:01Z,1.0, [FLog::SingleSurfaceApp] setStage: (stage:LuaApp)',
            '2026-12-16T00:00:05Z,5.0, [FLog::SingleSurfaceApp] setStage: (stage:UGCGame)',
            '2026-12-16T00:00:10Z,10.0, [FLog::Network] Connection accepted',
        ]
        self.assertEqual(reiya._classify_log_events(events, 20.0)[0], 'ingame')

        # Teleport teardown within TELEPORT_TEARDOWN_SECONDS stays ingame
        events_tp = events + ['2026-12-16T00:00:14Z,14.0, [FLog::NetworkClient] Client:Disconnect']
        self.assertEqual(reiya._classify_log_events(events_tp, 40.0)[0], 'ingame')

        # Real leave after LEAVE_QUIET_SECONDS becomes disconnected
        events_leave = events + ['2026-12-16T00:00:30Z,30.0, [FLog::NetworkClient] Client:Disconnect']
        self.assertEqual(reiya._classify_log_events(events_leave, 50.0)[0], 'disconnected')

        # Explicit error code 277 -> disconnected
        events_err = events + ['2026-12-16T00:00:40Z,40.0, Error code: 277']
        self.assertEqual(reiya._classify_log_events(events_err, 41.0)[0], 'disconnected')

    def test_fastflags_allowlist_and_lowgfx_memoization(self):
        allowed = set(reiya.parse_flag_allowlist(reiya.FLAG_ALLOWLIST_FALLBACK))
        self.assertIn('DFIntDebugFRMQualityLevelOverride', allowed)
        flags = reiya.build_fastflags({'graphics_preset': 'Lowest', 'ff_custom': {'CustomFlag': 'True'}})
        self.assertEqual(flags['DFIntDebugFRMQualityLevelOverride'], '1')
        self.assertEqual(flags['DFFlagDisableDPIScale'], 'True')
        self.assertEqual(flags['DFIntCSGLevelOfDetailSwitchingDistance'], '0')
        self.assertEqual(flags['FIntGrassMovementReducedMotionFactor'], '0')
        self.assertEqual(flags['FFlagDisablePostFx'], 'True')
        self.assertEqual(flags['FIntRenderShadowIntensity'], '0')
        self.assertEqual(flags['FIntDebugTextureManagerSkipMips'], '8')
        self.assertEqual(flags['DFFlagDebugRenderForceTechnologyVoxel'], 'True')
        self.assertEqual(flags['CustomFlag'], 'True')
        self.assertIn('MasterVolume = 0', reiya.LOWGFX_LUA)
        self.assertIn('QualityLevel1', reiya.LOWGFX_LUA)

    def test_apply_roblox_basic_settings_mutes_and_sets_lowest_quality(self):
        orig_xml = (
            '<roblox version="4"><Item class="UserGameSettings"><Properties>'
            '<float name="MasterVolume">0.8</float>'
            '<token name="SavedQualityLevel">7</token>'
            '</Properties></Item></roblox>'
        )
        written = {}

        def fake_run(cmd, timeout=5, input_text=None):
            if 'cat ' in cmd and 'appData/LocalStorage/GlobalBasicSettings_13.xml' in cmd:
                return subprocess.CompletedProcess(cmd, 0, orig_xml, '')
            if 'base64 -d' in cmd:
                b64 = cmd.split('echo ', 1)[1].split(' | base64 -d', 1)[0]
                written['xml'] = base64.b64decode(b64).decode('utf-8')
                return subprocess.CompletedProcess(cmd, 0, '', '')
            return subprocess.CompletedProcess(cmd, 0, '', '')

        with mock.patch.object(reiya, 'run_cmd', side_effect=fake_run):
            self.assertTrue(reiya.apply_roblox_basic_settings('free.nokaA', mute_sound=True, lowest_graphics=True))
        self.assertIn('<float name="MasterVolume">0</float>', written['xml'])
        self.assertIn('<token name="SavedQualityLevel">1</token>', written['xml'])

        old_state = reiya._lowgfx_synced_state
        try:
            reiya._lowgfx_synced_state = None
            ok = subprocess.CompletedProcess('cmd', 0, '', '')
            with mock.patch.object(reiya, 'run_cmd', return_value=ok) as run_cmd:
                reiya.sync_lowgfx_script(True)
                first_calls = run_cmd.call_count
                reiya.sync_lowgfx_script(True)  # memoized: no extra su forks
                self.assertEqual(run_cmd.call_count, first_calls)
                self.assertGreater(first_calls, 0)
                # Ensure echo | base64 -d is used (vu does not forward stdin)
                for call in run_cmd.call_args_list:
                    self.assertIn('echo ', call.args[0])
                    self.assertIsNone(call.kwargs.get('input_text'))
        finally:
            reiya._lowgfx_synced_state = old_state

    def test_launch_validation(self):
        ok = subprocess.CompletedProcess('cmd', 0, 'Starting: Intent', '')
        with mock.patch.object(reiya, 'run_cmd', return_value=ok) as run_cmd:
            self.assertTrue(reiya.launch_game('com.roblox.client', '12345'))
            self.assertFalse(reiya.launch_game('bad;package', '12345'))
            self.assertFalse(reiya.launch_game('com.roblox.client', '123;rm'))
            self.assertEqual(run_cmd.call_count, 1)

    def test_parse_curl_http_response_and_private_share_csrf_retry(self):
        raw = (
            'HTTP/1.1 100 Continue\r\n\r\n'
            'HTTP/2 403\r\n'
            'x-csrf-token: abc123\r\n'
            'content-type: application/json\r\n\r\n'
            '{"errors":[]}'
        )
        status, headers, body = reiya._parse_curl_http_response(raw)
        self.assertEqual(status, 403)
        self.assertEqual(headers['x-csrf-token'], 'abc123')
        self.assertEqual(body, '{"errors":[]}')

        reiya._private_share_urls.clear()
        cookie_res = subprocess.CompletedProcess('su', 0, '_|WARNING:-DO-NOT-SHARE-THIS|--abc', '')
        post_responses = [
            (403, {'x-csrf-token': 'tok1'}, ''),
            (200, {}, json.dumps({'privateServerInviteData': {'status': 'Valid', 'placeId': 123456, 'linkCode': 'XYZ99'}})),
        ]
        with mock.patch.object(reiya, 'run_cmd', return_value=cookie_res), \
             mock.patch.object(reiya, '_curl_post', side_effect=post_responses) as curl_post:
            urls = reiya._resolve_private_share_urls(
                'free.nokaA', 'roblox://navigation/share_links?code=TESTCODE&type=Server'
            )
        self.assertEqual(curl_post.call_count, 2)
        self.assertEqual(urls[0], 'roblox://placeId=123456&linkCode=XYZ99')

    def test_take_screenshot_uses_run_cmd_and_cleans_up(self):
        png_bytes = b'\x89PNG\r\n\x1a\nfake-png-data'
        b64 = base64.b64encode(png_bytes).decode('ascii')
        res = subprocess.CompletedProcess('su', 0, b64, '')
        with tempfile.TemporaryDirectory() as td:
            out_path = str(Path(td) / 'shot.png')
            with mock.patch.object(reiya, 'run_cmd', return_value=res) as run_cmd:
                saved = reiya.take_screenshot(out_path)
            self.assertEqual(saved, out_path)
            self.assertEqual(Path(out_path).read_bytes(), png_bytes)
            self.assertIn('rm -f /sdcard/rei_rejoin_webhook.png', run_cmd.call_args.args[0])

    def test_stop_joins_worker_and_handles_failed_root_probe(self):
        old_cfg = reiya.config
        try:
            reiya.config = reiya.validate_config({'selected_packages': ['free.nokaA'], 'rotation_backup': {'accel': '1', 'user': '0'}})
            engine = reiya.TerminalRejoinLoop()
            engine.running = True
            engine.stop_event = threading.Event()
            event = engine.stop_event
            engine.thread = threading.Thread(target=lambda: event.wait(5))
            engine.thread.start()
            # Failed root probe (None) must NOT restore rotation
            with mock.patch.object(reiya, 'get_running_packages', return_value=None), \
                 mock.patch.object(reiya, 'restore_rotation') as restore:
                engine.stop()
            restore.assert_not_called()
            self.assertTrue(event.is_set())
            self.assertFalse(engine.thread.is_alive())
            self.assertFalse(engine.running)

            # Confirmed empty set() DOES restore rotation
            with mock.patch.object(reiya, 'get_running_packages', return_value=set()), \
                 mock.patch.object(reiya, 'restore_rotation') as restore:
                engine.stop()
            restore.assert_called_once()
        finally:
            reiya.config = old_cfg

    def test_get_package_username_nonblocking_mode(self):
        reiya._roblox_username_cache.clear()
        with mock.patch.object(reiya, 'get_roblox_username') as probe:
            name = reiya.get_package_username('free.nokaA', {}, 1, allow_probe=False)
        probe.assert_not_called()
        self.assertEqual(name, 'nokaA')

    def test_parse_login_cookies_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'cookies.txt'
            p.write_text('FishIt_Place_ID = 12345\nAccount_ID = _|WARNING:cookie1\n\nPlace_ID = 67890\nAccount_ID = _|WARNING:cookie2\n', encoding='utf-8')
            parsed = reiya.parse_login_cookies_file(str(p))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0], {'label': 'FishIt', 'place_id': '12345', 'cookie': '_|WARNING:cookie1'})
        self.assertEqual(parsed[1], {'label': 'Game', 'place_id': '67890', 'cookie': '_|WARNING:cookie2'})

    def test_maintenance_thread_uses_default_config_interval(self):
        t = reiya.MaintenanceThread(['free.nokaA'], {}, threading.Event(), lambda _: None)
        self.assertEqual(t.interval, reiya.DEFAULT_CONFIG['maintenance_interval_hours'] * 3600)

    def test_process_ram_parsers(self):
        self.assertEqual(reiya._parse_process_ram_kb('TOTAL PSS: 345,678 TOTAL RSS: 400000'), 345678)
        self.assertEqual(reiya._parse_process_ram_kb(' TOTAL  123456  42  9'), 123456)
        self.assertEqual(reiya._parse_process_ram_kb('total,654321,2,3'), 654321)
        self.assertIsNone(reiya._parse_process_ram_kb('No process found'))

    def test_process_ram_pss_and_cache(self):
        reiya._process_ram_cache.clear()
        output = subprocess.CompletedProcess('cmd', 0, 'TOTAL PSS: 204800 TOTAL RSS: 250000', '')
        with mock.patch.object(reiya, 'run_cmd', return_value=output) as run_cmd:
            self.assertEqual(reiya.get_process_ram('com.roblox.client', force=True), 200)
            self.assertEqual(reiya.get_process_ram('com.roblox.client'), 200)
            self.assertEqual(run_cmd.call_count, 1)
        self.assertEqual(reiya.format_process_ram(200), '200 MB')
        self.assertEqual(reiya.format_process_ram(None), 'N/A')

    def test_process_ram_proc_fallback(self):
        reiya._process_ram_cache.clear()
        failed = subprocess.CompletedProcess('cmd', 1, '', '')
        proc_values = subprocess.CompletedProcess('cmd', 0, '102400\n51200\n', '')
        with mock.patch.object(reiya, 'run_cmd', side_effect=[failed, failed, failed, proc_values]):
            self.assertEqual(reiya.get_process_ram('com.roblox.client', force=True), 150)

    def test_app_ram_sampler_updates_status(self):
        samples = []
        worker = None

        def receive(package, ram_mb):
            samples.append((package, ram_mb))
            worker.stop()

        worker = reiya.AppRamThread(['com.roblox.client'], 10, receive)
        with mock.patch.object(reiya, 'get_process_ram', return_value=321), \
             mock.patch.object(reiya, 'get_roblox_username', return_value='TestUser'):
            worker.start()
            worker.join(timeout=2)
        self.assertEqual(samples, [('com.roblox.client', 321)])
        self.assertFalse(worker.is_alive())

    def test_webhook_contains_uptime_and_cached_app_ram(self):
        statuses = {'com.roblox.client': {'status': 'Ingame', 'ram_mb': 321}}
        sent = subprocess.CompletedProcess('curl', 0, '204', '')
        with mock.patch.object(reiya, 'get_cpu_usage', return_value=12.5), \
             mock.patch.object(reiya, 'get_ram_usage', return_value=(2.0, 4.0)), \
             mock.patch.object(reiya, 'get_device_name', return_value='Device'), \
             mock.patch.object(reiya, 'take_screenshot', return_value=None), \
             mock.patch.object(reiya.subprocess, 'run', return_value=sent) as curl:
            reiya.send_discord_webhook('https://discord.com/api/webhooks/1/token', statuses, time.time() - 3661)
        payload_arg = next(arg for arg in curl.call_args.args[0] if arg.startswith('payload_json='))
        self.assertIn('Monitor Uptime', payload_arg)
        self.assertIn('01h:01m:01s', payload_arg)
        self.assertIn('App RAM: 321 MB', payload_arg)

    def test_dashboard_contains_uptime_and_app_ram(self):
        engine = reiya.TerminalRejoinLoop()
        engine.running = True
        engine.start_time = time.time() - 3661
        engine.set_status('com.roblox.client', 'Ingame', ram_mb=321)
        cfg = dict(reiya.DEFAULT_CONFIG, selected_packages=['com.roblox.client'], dashboard_refresh_interval=0.5)
        output = io.StringIO()
        with mock.patch.object(reiya, 'clear_terminal_screen'), \
             mock.patch.object(reiya, 'get_cpu_usage', return_value=12.5), \
             mock.patch.object(reiya, 'get_ram_usage', return_value=(2.0, 4.0)), \
             mock.patch.object(reiya, 'get_package_username', return_value='User') as get_user, \
             redirect_stdout(output):
            thread = threading.Thread(target=engine.render_live_dashboard, args=(cfg,))
            thread.start()
            time.sleep(0.1)
            engine.running = False
            thread.join(timeout=2)
        rendered = output.getvalue()
        self.assertIn('UPTIME: 01h:01m:', rendered)
        self.assertIn('Stat', rendered)
        self.assertIn('RAM', rendered)
        self.assertIn('Ingame', rendered)
        self.assertIn('321M', rendered)
        self.assertTrue(get_user.called)
        self.assertIs(get_user.call_args.kwargs.get('allow_probe'), False)

    def test_dashboard_ignores_startup_enter_and_stops_after_grace(self):
        engine = reiya.TerminalRejoinLoop()
        engine.running = True
        engine.start_time = time.time()
        cfg = dict(reiya.DEFAULT_CONFIG, selected_packages=['com.roblox.client'], dashboard_refresh_interval=0.5)
        output = io.StringIO()
        # Simulate non-tty POSIX stdin returning a stray newline during grace, then EOF
        fake_stdin = mock.Mock()
        fake_stdin.readline.side_effect = ['\n', '']
        with mock.patch.object(reiya, 'DASHBOARD_INPUT_GRACE_SECONDS', 0.3), \
             mock.patch.object(reiya.os, 'name', 'posix'), \
             mock.patch.object(reiya.sys, 'stdin', fake_stdin), \
             mock.patch.object(reiya.os, 'isatty', return_value=False), \
             mock.patch.object(reiya.select, 'select', return_value=([fake_stdin], [], [])), \
             mock.patch.object(reiya, 'get_cpu_usage', return_value=5.0), \
             mock.patch.object(reiya, 'get_ram_usage', return_value=(1.0, 4.0)), \
             mock.patch.object(reiya, 'get_package_username', return_value='User'), \
             redirect_stdout(output):
            thread = threading.Thread(target=engine.render_live_dashboard, args=(cfg,))
            thread.start()
            time.sleep(0.15)
            # Stray startup Enter + EOF must NOT have stopped the engine
            self.assertTrue(engine.running)
            engine.running = False
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
