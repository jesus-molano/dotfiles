"""Hermetic provider/focus/startup/fallback tests. Never launch a real desktop."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
PROVIDER = ROOT / 'home/dot_local/bin/executable_ai-provider'
APP = ROOT / 'home/dot_local/bin/executable_hypr-ai'
HUB_STATUS = ROOT / 'home/dot_local/bin/executable_ai-hub-status'


@unittest.skipIf(os.name == 'nt', 'Hyprland Linux adapter')
class AIDesktopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ai desktop ')
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.bin = self.home / 'bin'
        self.bin.mkdir()
        self.clients = self.home / 'clients.json'
        self.clients.write_text('[]')
        self.log = self.home / 'calls'
        self.log.touch()
        self.env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / '.config'),
            XDG_STATE_HOME=str(self.home / '.state'), XDG_RUNTIME_DIR=str(self.home / 'run'),
            PATH=str(self.bin) + ':' + os.environ['PATH'], AI_PROVIDER_BIN=str(PROVIDER),
            HYPRCTL_BIN=str(self.bin / 'hyprctl'), UWSM_BIN=str(self.bin / 'uwsm'),
            CLAUDE_DESKTOP_BIN=str(self.bin / 'desktop'), CLAUDE_DESKTOP_RUNTIME=str(self.bin / 'desktop'),
            CHATGPT_BIN=str(self.bin / 'desktop'), CHATGPT_RUNTIME=str(self.bin / 'desktop'),
            ANTIGRAVITY_BIN=str(self.bin / 'desktop'), ANTIGRAVITY_RUNTIME=str(self.bin / 'desktop'),
            T3CODE_BIN=str(self.bin / 'desktop'), T3CODE_RUNTIME=str(self.bin / 'desktop'),
            T3_CLI_BIN=str(self.bin / 't3'),
            TEST_LOG=str(self.log), TEST_CLIENTS=str(self.clients), TEST_VISIBLE='false',
            TEST_CLASS='com.anthropic.Claude', TEST_WORKSPACE='ai',
            TEST_ACTIVE_CLASS='', TEST_ACTIVE_WORKSPACE='')
        self.script('desktop', 'exit 0')
        self.script('agy', 'exit 0')
        self.script('claude', 'exit 0')
        self.script('codex', 'exit 0')
        self.script('t3', '''if [[ -n "${TEST_T3_FAIL_COUNT:-}" ]]; then
  count_file="${TEST_LOG}.t3count"
  count=$(cat "$count_file" 2>/dev/null || echo 0)
  count=$((count + 1))
  printf '%s' "$count" > "$count_file"
  if ((count <= TEST_T3_FAIL_COUNT)); then
    printf 't3-fail:%s\\n' "$*" >> "$TEST_LOG"
    exit 1
  fi
fi
printf 't3:%s\\n' "$*" >> "$TEST_LOG"''')
        self.script('desktop-notify', 'printf "notify:%s\\n" "$*" >> "$TEST_LOG"')
        self.script('hyprctl', '''case "$1" in
clients) cat "$TEST_CLIENTS" ;;
monitors) if [[ $TEST_VISIBLE == true ]]; then printf '[{"specialWorkspace":{"name":"special:%s"}}]\\n' "$TEST_WORKSPACE"; else echo '[]'; fi ;;
activewindow) if [[ -n ${TEST_ACTIVE_CLASS:-} ]]; then printf '{"class":"%s","workspace":{"name":"%s"}}\\n' "$TEST_ACTIVE_CLASS" "${TEST_ACTIVE_WORKSPACE:-special:ai}"; else echo '{}'; fi ;;
eval) printf 'eval:%s\\n' "$2" >> "$TEST_LOG" ;;
esac''')
        self.script('uwsm', '''printf 'launch:%s\\n' "$*" >> "$TEST_LOG"
if [[ "$*" != *ghostty* ]]; then
printf '[{"class":"%s","workspace":{"name":"special:%s"}}]\\n' "$TEST_CLASS" "$TEST_WORKSPACE" > "$TEST_CLIENTS"
fi''')

    def script(self, name, body):
        path = self.bin / name
        path.write_text('#!/usr/bin/env bash\nset -eu\n' + body + '\n')
        path.chmod(0o755)

    def run_app(self, *args, **env):
        result = subprocess.run([str(APP), *args], env=dict(self.env, **env), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.log.read_text()

    def provider(self, *args):
        return subprocess.run([str(PROVIDER), *args], env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def test_default_and_switch_preserves_host_no_launch(self):
        self.assertEqual(self.provider(), 'claude')
        path = self.home / '.config/dotfiles/host.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema = 1\nbundles = []\n[audio]\nmode = "keep"\n')
        self.assertEqual(self.provider('set', 'codex'), 'codex')
        self.assertIn('mode = "keep"', path.read_text())
        self.assertEqual(self.provider(), 'codex')
        self.assertEqual(self.log.read_text(), '')
        self.provider('set', 'claude')
        self.assertEqual(self.provider(), 'claude')
        self.assertEqual(path.read_text().count('[ai]'), 1)
        # A stale lock file is harmless: the kernel owns the actual flock.
        self.assertTrue((path.parent / '.ai-provider.lock').exists())
        self.provider('set', 'codex')
        self.assertEqual(self.provider(), 'codex')
        self.assertEqual(self.provider('list').splitlines(), ['antigravity', 'claude', 'codex', 't3code'])
        self.assertEqual(self.provider('cycle'), 't3code')
        self.assertEqual(self.provider('label'), 'T3 Code')
        self.assertEqual(self.provider('cli'), 't3')
        self.assertEqual(self.provider('class'), 'com.t3tools.T3Code')
        self.assertEqual(self.provider('workspace'), 'ai')
        self.assertEqual(self.provider('cycle'), 'antigravity')
        self.assertEqual(self.provider('label'), 'Antigravity')
        self.assertEqual(self.provider('cli'), 'agy')
        self.assertEqual(self.provider('cycle'), 'claude')

    def test_startup_does_not_wait_for_desktop_process_exit(self):
        release = self.home / 'release'
        body = (self.bin / 'uwsm').read_text() + '\nwhile [[ ! -e "$TEST_RELEASE" ]]; do sleep 0.05; done\n'
        (self.bin / 'uwsm').write_text(body)
        try:
            result = subprocess.run([str(APP), '--focus'], env=dict(self.env, TEST_RELEASE=str(release)),
                                    capture_output=True, text=True, timeout=4)
            self.assertEqual(result.returncode, 0, result.stderr)
        finally:
            release.touch()

    def test_toggle_and_focus_visible_do_not_launch(self):
        for name in ('antigravity', 'claude', 'codex', 't3code'):
            self.assertEqual(self.provider('workspace', name), 'ai')
        self.clients.write_text(json.dumps([{'class': 'com.anthropic.Claude', 'workspace': {'name': 'special:ai'}}]))
        # 1. Hidden special:ai reveals it and focuses the active provider tab.
        hidden = self.run_app()
        self.assertIn('toggle_special("ai")', hidden)
        self.assertIn(r'com\\.anthropic\\.Claude', hidden)
        self.assertNotIn('launch:', hidden)
        # 2. Visible special:ai already focused on active provider hides it.
        self.log.write_text('')
        hide = self.run_app(TEST_VISIBLE='true', TEST_ACTIVE_CLASS='com.anthropic.Claude')
        self.assertIn('toggle_special("ai")', hide)
        self.assertNotIn('hl.dsp.focus', hide)
        self.assertNotIn('launch:', hide)
        # 3. Visible special:ai on another tab switches focus without hiding.
        self.log.write_text('')
        switch_tab = self.run_app(TEST_VISIBLE='true', TEST_ACTIVE_CLASS='antigravity-app')
        self.assertIn('hl.dsp.focus', switch_tab)
        self.assertIn(r'com\\.anthropic\\.Claude', switch_tab)
        self.assertNotIn('toggle_special', switch_tab)
        self.assertNotIn('launch:', switch_tab)
        # 4. Visible special:ai with --focus keeps it visible and focuses the tab.
        self.log.write_text('')
        keep_open = self.run_app('--focus', TEST_VISIBLE='true', TEST_ACTIVE_CLASS='com.anthropic.Claude')
        self.assertIn('hl.dsp.focus', keep_open)
        self.assertNotIn('toggle_special', keep_open)
        self.assertNotIn('launch:', keep_open)
        self.assertIn(r'com\\.anthropic\\.Claude', keep_open)
        # 5. Hidden special:ai with --provider codex --focus reveals and focuses codex tab.
        self.log.write_text('')
        self.clients.write_text(json.dumps([{'class': 'codex-desktop', 'workspace': {'name': 'special:ai'}}]))
        codex_focus = self.run_app('--provider', 'codex', '--focus', TEST_CLASS='codex-desktop')
        self.assertIn('toggle_special("ai")', codex_focus)
        self.assertIn('codex-desktop', codex_focus)
        self.assertNotIn('launch:', codex_focus)
        self.assertEqual(self.provider(), 'claude')
        # 6. Same class focused on a normal workspace (not special:ai) focuses instead of hiding.
        self.log.write_text('')
        self.clients.write_text(json.dumps([{'class': 'com.anthropic.Claude', 'workspace': {'name': 'special:ai'}}]))
        other_ws = self.run_app(TEST_VISIBLE='true', TEST_ACTIVE_CLASS='com.anthropic.Claude', TEST_ACTIVE_WORKSPACE='3')
        self.assertIn('hl.dsp.focus', other_ws)
        self.assertNotIn('toggle_special', other_ws)
        # 7. Empty activewindow ({}) focuses instead of hiding.
        self.log.write_text('')
        empty_active = self.run_app(TEST_VISIBLE='true', TEST_ACTIVE_CLASS='')
        self.assertIn('hl.dsp.focus', empty_active)
        self.assertNotIn('toggle_special', empty_active)
        # 8. Failing monitors IPC returns non-zero without toggling special:ai closed.
        self.log.write_text('')
        bad_hyprctl = self.home / 'bad-hyprctl'
        bad_hyprctl.write_text('#!/usr/bin/env bash\ncase "$1" in clients) cat "$TEST_CLIENTS" ;; *) exit 1 ;; esac\n')
        bad_hyprctl.chmod(0o755)
        failed = subprocess.run([str(APP), '--focus'], env=dict(self.env, HYPRCTL_BIN=str(bad_hyprctl)),
                                capture_output=True, text=True)
        self.assertEqual(failed.returncode, 2)
        self.assertNotIn('toggle_special', self.log.read_text())

    def test_two_background_starts_launch_once_no_focus(self):
        self.run_app('--background')
        result = self.run_app('--background')
        self.assertEqual(result.count('launch:'), 1)
        self.assertNotIn('eval:', result)

    def test_explicit_codex_independent_of_preference(self):
        result = self.run_app('--provider', 'codex', TEST_CLASS='codex-desktop', TEST_WORKSPACE='ai')
        self.assertIn('toggle_special("ai")', result)
        self.assertIn('codex-desktop', result)
        self.assertEqual(self.provider(), 'claude')

    def test_fallback_preserves_provider_and_directory(self):
        repo = self.home / 'Repo With Spaces'
        repo.mkdir()
        result = self.run_app('--directory', str(repo), CLAUDE_DESKTOP_RUNTIME=str(self.home / 'missing'))
        self.assertIn('launch:app -t service -- ghostty --working-directory=' + str(repo), result)
        self.assertIn('claude', result)
        self.assertNotIn('codex', result)
        self.assertNotIn('eval:', result)

    def test_missing_desktop_background_does_not_launch_cli(self):
        result = self.run_app('--background', CLAUDE_DESKTOP_RUNTIME=str(self.home / 'missing'))
        self.assertEqual(result, '')

    def test_antigravity_passes_directory_and_cli_mode_uses_zellij_ai_layout(self):
        repo = self.home / 'Project'
        repo.mkdir()
        result = self.run_app('--provider', 'antigravity', '--directory', str(repo),
                              TEST_CLASS='antigravity-app', TEST_WORKSPACE='ai')
        self.assertIn(f'launch:app -- {self.bin / "desktop"} {repo}', result)

        # Even when an Antigravity window already exists, --directory opens the target folder.
        self.log.write_text('')
        repo2 = self.home / 'ProjectTwo'
        repo2.mkdir()
        self.clients.write_text(json.dumps([{'class': 'antigravity-app', 'workspace': {'name': '3'}}]))
        result2 = self.run_app('--provider', 'antigravity', '--directory', str(repo2),
                               TEST_CLASS='antigravity-app', TEST_WORKSPACE='ai')
        self.assertIn(f'launch:app -- {self.bin / "desktop"} {repo2}', result2)

        self.log.write_text('')
        layouts = self.home / '.config/zellij/layouts'
        layouts.mkdir(parents=True)
        (layouts / 'ai.kdl').write_text('layout {}\n')
        self.script('zellij', 'exit 0')
        cli_result = self.run_app('--provider', 'antigravity', '--cli', '--directory', str(repo))
        self.assertIn('launch:app -t service -- ghostty', cli_result)
        self.assertIn('zellij attach --create ai_antigravity_', cli_result)
        self.assertIn('--default-shell agy --default-layout ai', cli_result)

    def test_ai_hub_status_emits_secret_free_json(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'codex', 'enabled': True},
                {'id': 'claude', 'enabled': False},
            ]
        }))
        self.script('codexbar', '''if [[ "$*" == *"--provider all"* ]]; then exit 99; fi
if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","usage":{"identity":{"accountEmail":"secret@example.com"},"primary":{"usedPercent":40,"windowMinutes":10080,"resetsAt":"2099-01-01T00:00:00Z"}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","usage":{"primary":{"usedPercent":25,"windowMinutes":300,"resetDescription":"2h"}}}]'
fi''')
        self.provider('set', 'antigravity')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        self.assertNotIn('secret@example.com', proc.stdout)
        data = json.loads(proc.stdout)
        self.assertEqual(data['active'], 'antigravity')
        self.assertEqual(data['short'], 'AGY')
        by_id = {row['id']: row for row in data['providers']}
        self.assertEqual(by_id['antigravity']['remaining'], 60)
        self.assertEqual(by_id['antigravity']['window'], '7d')
        self.assertEqual(by_id['codex']['remaining'], 75)
        self.assertEqual(by_id['codex']['window'], '5h')
        self.assertFalse(by_id['claude']['enabled'])

    def test_ai_hub_status_does_not_report_offline_or_unknown_usage_as_full(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'codex', 'enabled': True},
                {'id': 'claude', 'enabled': False},
            ]
        }))
        self.script('codexbar', '''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","source":"offline","diagnostic":"Live Antigravity usage is unavailable; showing offline data. Antigravity CLI is signed out. Run agy in a terminal to sign in, then retry.","usage":{"primary":null,"secondary":null,"tertiary":null,"extraRateWindows":[{"title":"Offline · 17 conversations","usageKnown":false,"window":{"usedPercent":0}}]}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","source":"cli","usage":{"primary":null,"extraRateWindows":[{"title":"Offline count","usageKnown":false,"window":{"usedPercent":0}},{"title":"Session","usageKnown":true,"window":{"usedPercent":35,"windowMinutes":300}}]}}]'
fi''')
        self.provider('set', 'antigravity')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        by_id = {row['id']: row for row in data['providers']}
        self.assertIsNone(by_id['antigravity']['remaining'])
        self.assertEqual(
            by_id['antigravity']['error'],
            'Antigravity CLI is signed out. Run agy in a terminal to sign in, then retry.',
        )
        self.assertEqual(by_id['codex']['remaining'], 65)
        self.assertEqual(by_id['codex']['error'], '')

    def test_t3code_opens_project_via_t3_app_and_toggles_cleanly(self):
        repo = self.home / 'T3 Repo'
        repo.mkdir()
        # 1. Cold start launches t3code, focuses it, retries t3 app until IPC is ready.
        cold = self.run_app(
            '--provider', 't3code', '--directory', str(repo),
            TEST_CLASS='com.t3tools.T3Code', TEST_WORKSPACE='ai', TEST_T3_FAIL_COUNT='1',
        )
        self.assertIn(f'launch:app -- {self.bin / "desktop"}', cold)
        self.assertIn(r'com\\.t3tools\\.T3Code', cold)
        self.assertIn(f't3-fail:app {repo}', cold)
        self.assertIn(f't3:app {repo}', cold)

        # 2. Already running focuses without relaunching uwsm and invokes t3 app directly.
        self.log.write_text('')
        warm = self.run_app(
            '--provider', 't3code', '--focus', '--directory', str(repo),
            TEST_VISIBLE='true', TEST_ACTIVE_CLASS='antigravity-app',
            TEST_CLASS='com.t3tools.T3Code', TEST_WORKSPACE='ai',
        )
        self.assertNotIn('launch:', warm)
        self.assertIn(r'com\\.t3tools\\.T3Code', warm)
        self.assertIn(f't3:app {repo}', warm)

        # 3. Toggle without --directory hides special:ai and does not invoke t3 app.
        self.log.write_text('')
        toggle = self.run_app(
            '--provider', 't3code',
            TEST_VISIBLE='true', TEST_ACTIVE_CLASS='com.t3tools.T3Code',
            TEST_CLASS='com.t3tools.T3Code', TEST_WORKSPACE='ai',
        )
        self.assertIn('toggle_special("ai")', toggle)
        self.assertNotIn('t3:', toggle)

        # 4. Background startup launches without focus or calling t3 app.
        self.log.write_text('')
        self.clients.write_text('[]')
        background = self.run_app(
            '--provider', 't3code', '--background', '--directory', str(repo),
            TEST_CLASS='com.t3tools.T3Code', TEST_WORKSPACE='ai',
        )
        self.assertEqual(background.count('launch:'), 1)
        self.assertNotIn('eval:', background)
        self.assertNotIn('t3:', background)

        # 5. Passing --directory without --focus keeps an active T3 Code window visible and opens the repo.
        self.log.write_text('')
        self.clients.write_text(json.dumps([{'class': 'com.t3tools.T3Code', 'workspace': {'name': 'special:ai'}}]))
        keep_open = self.run_app(
            '--provider', 't3code', '--directory', str(repo),
            TEST_VISIBLE='true', TEST_ACTIVE_CLASS='com.t3tools.T3Code',
            TEST_CLASS='com.t3tools.T3Code', TEST_WORKSPACE='ai',
        )
        self.assertIn('hl.dsp.focus', keep_open)
        self.assertNotIn('toggle_special', keep_open)
        self.assertIn(f't3:app {repo}', keep_open)

    def test_ai_hub_status_supports_t3code_without_querying_codexbar_for_it(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'codex', 'enabled': True},
                {'id': 'claude', 'enabled': False},
                {'id': 't3code', 'enabled': True},
            ]
        }))
        self.script('codexbar', '''printf '%s\\n' "$*" >> "$TEST_LOG"
if [[ "$*" == *"--provider t3code"* ]]; then exit 99; fi
printf '[{"provider":"ok","usage":{"primary":{"usedPercent":10,"windowMinutes":300}}}]'
''')
        self.provider('set', 't3code')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertEqual(data['active'], 't3code')
        self.assertEqual(data['label'], 'T3 Code')
        self.assertEqual(data['short'], 'T3')
        self.assertEqual([row['id'] for row in data['providers']], ['antigravity', 'claude', 'codex'])
        self.assertNotIn('--provider t3code', self.log.read_text())

    def test_ai_hub_shows_all_codexbar_providers_and_toggle_controls(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'version': 1,
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'claude', 'enabled': True},
                {'id': 'codex', 'enabled': True},
            ]
        }))
        self.script('codexbar', '''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","usage":{"identity":{"accountEmail":"secret@example.com"},"primary":{"usedPercent":15,"windowMinutes":10080}}}]'
elif [[ "$*" == *"--provider claude"* ]]; then
  printf '[{"provider":"claude","usage":{"identity":{"accountEmail":"secret@example.com"},"primary":{"usedPercent":2,"windowMinutes":300}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","usage":{"identity":{"accountEmail":"secret@example.com"},"primary":{"usedPercent":23,"windowMinutes":43200}}}]'
fi''')
        self.provider('set', 't3code')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        self.assertNotIn('secret@example.com', proc.stdout)
        data = json.loads(proc.stdout)
        self.assertEqual(data['active'], 't3code')
        by_id = {row['id']: row for row in data['providers']}
        self.assertEqual(set(by_id), {'antigravity', 'claude', 'codex'})
        self.assertTrue(all(by_id[pid]['enabled'] for pid in ('antigravity', 'claude', 'codex')))
        self.assertEqual((by_id['antigravity']['remaining'], by_id['antigravity']['window']), (85, '7d'))
        self.assertEqual((by_id['claude']['remaining'], by_id['claude']['window']), (98, '5h'))
        self.assertEqual((by_id['codex']['remaining'], by_id['codex']['window']), (77, '30d'))

        panel_src = (ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/panel.luau').read_text(encoding='utf-8')
        self.assertNotIn('row.enabled == true or pid == activeId', panel_src)
        for marker in (
            'onToggleAntigravity',
            'onToggleClaude',
            'onToggleCodex',
            'codexbar config %s --provider %s --json',
        ):
            self.assertIn(marker, panel_src)

        plugin_manifest = tomllib.loads(
            (ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/plugin.toml').read_text(encoding='utf-8')
        )
        self.assertGreaterEqual(plugin_manifest['panel'][0]['height'], 500)

    def test_ai_hub_status_timeout_is_concise_and_bar_budget_exceeds_provider_timeout(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'version': 1,
            'providers': [
                {'id': 'claude', 'enabled': True},
                {'id': 'codex', 'enabled': True},
            ]
        }))
        self.script('codexbar', '''if [[ "$*" == *"--provider claude"* ]]; then
  sleep 1
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","usage":{"primary":{"usedPercent":20,"windowMinutes":43200}}}]'
fi''')
        proc = subprocess.run(
            [str(HUB_STATUS)],
            env=dict(self.env, CODEXBAR_CONFIG=str(cfg), CODEXBAR_BIN=str(self.bin / 'codexbar'),
                     CODEXBAR_TIMEOUT='0.2'),
            capture_output=True, text=True, check=True,
        )
        data = json.loads(proc.stdout)
        by_id = {row['id']: row for row in data['providers']}
        self.assertIsNone(by_id['claude']['remaining'])
        self.assertEqual(by_id['claude']['error'], 'CodexBar timed out after 0.2s')
        self.assertNotIn("Command '[", by_id['claude']['error'])
        self.assertEqual(by_id['codex']['remaining'], 80)

        hub_src = HUB_STATUS.read_text(encoding='utf-8')
        self.assertIn('DEFAULT_CODEXBAR_TIMEOUT = 25.0', hub_src)
        bar_src = (ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/bar.luau').read_text(encoding='utf-8')
        self.assertIn('timeout 30s ai-hub-status', bar_src)
        self.assertIn('32000', bar_src)


if __name__ == '__main__':
    unittest.main()
