"""Hermetic provider/focus/startup/fallback tests. Never launch a real desktop."""
import json
import os
from pathlib import Path
import shutil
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
            GROKBOT_BIN=str(self.bin / 'desktop'), GROKBOT_RUNTIME=str(self.bin / 'desktop'),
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
        self.assertEqual(self.provider('clients'), 'claude,antigravity')
        self.assertEqual(self.provider('set', 'codex'), 'codex')
        self.assertIn('mode = "keep"', path.read_text())
        self.assertEqual(self.provider(), 'codex')
        self.assertEqual(self.provider('clients'), 'claude,antigravity,codex')
        self.assertEqual(self.log.read_text(), '')
        self.provider('set', 'claude')
        self.assertEqual(self.provider(), 'claude')
        self.assertEqual(path.read_text().count('[ai]'), 1)
        # A stale lock file is harmless: the kernel owns the actual flock.
        self.assertTrue((path.parent / '.ai-provider.lock').exists())
        self.assertEqual(self.provider('disable', 'codex'), 'claude,antigravity')
        self.assertEqual(self.provider('enable', 'codex'), 'claude,antigravity,codex')
        self.assertEqual(self.provider('clients'), 'claude,antigravity,codex')
        self.provider('set', 'codex')
        self.assertEqual(self.provider(), 'codex')
        self.assertEqual(self.provider('clients'), 'claude,antigravity,codex')
        self.assertEqual(self.provider('list').splitlines(), ['antigravity', 'claude', 'codex', 't3code', 'grokbot'])
        self.assertEqual(self.provider('cycle'), 't3code')
        self.assertEqual(self.provider('label'), 'T3 Code')
        self.assertEqual(self.provider('cli'), 't3')
        self.assertEqual(self.provider('class'), 'com.t3tools.T3Code')
        self.assertEqual(self.provider('workspace'), 'ai')
        self.assertEqual(self.provider('cycle'), 'grokbot')
        self.assertEqual(self.provider('label'), 'Grok Bot')
        self.assertEqual(self.provider('cli'), '')
        self.assertEqual(self.provider('class'), 'grok-bot')
        self.assertEqual(self.provider('workspace'), 'ai')
        self.assertEqual(self.provider('cycle'), 'antigravity')
        self.assertEqual(self.provider('label'), 'Antigravity')
        self.assertEqual(self.provider('cli'), 'agy')
        self.assertEqual(self.provider('cycle'), 'claude')
        self.assertEqual(self.provider('disable', 'codex'), 'claude,antigravity')
        self.assertEqual(self.provider('cycle'), 't3code')
        self.assertEqual(self.provider('cycle'), 'grokbot')
        self.assertEqual(self.provider('cycle'), 'antigravity')
        self.assertEqual(self.provider('clients'), 'claude,antigravity')
        # Setting an inactive client enables it in clients too.
        self.assertEqual(self.provider('set', 'codex'), 'codex')
        self.assertEqual(self.provider('clients'), 'claude,antigravity,codex')
        self.assertEqual(self.provider('disable', 'codex'), 'claude,antigravity')
        # Disabling default `claude` when `provider` is omitted in host.toml switches effective provider away.
        path.write_text('schema = 1\nbundles = []\n')
        self.assertEqual(self.provider('disable', 'claude'), 'antigravity')
        self.assertEqual(self.provider('get'), 'antigravity')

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
        for name in ('antigravity', 'claude', 'codex', 't3code', 'grokbot'):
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
        self.assertEqual(by_id['codex']['reset'], '2h')
        self.assertFalse(by_id['claude']['enabled'])

        # Strip duplicate leading "Resets" emitted by CodexBar CLI fallbacks.
        self.script('codexbar', '''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","usage":{"primary":{"usedPercent":10,"windowMinutes":300,"resetDescription":"Resets 6:30pm (Atlantic/Canary)"}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","usage":{"primary":{"usedPercent":10,"windowMinutes":300,"resetDescription":"Resets6:30pm(Atlantic/Canary)·3h36mof5h"}}}]'
fi''')
        proc_reset = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                                    CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id_reset = {row['id']: row for row in json.loads(proc_reset.stdout)['providers']}
        self.assertEqual(by_id_reset['antigravity']['reset'], '6:30pm (Atlantic/Canary)')
        self.assertEqual(by_id_reset['codex']['reset'], '6:30pm(Atlantic/Canary)·3h36mof5h')

    def test_ai_hub_status_collects_multi_window_and_single_window_limits(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'claude', 'enabled': True},
                {'id': 'codex', 'enabled': True},
            ]
        }))
        self.script('codexbar', '''if [[ "$*" == *"--provider claude"* ]]; then
  printf '[{"provider":"claude","rateWindowLabels":{"primary":"Session","secondary":"Weekly","tertiary":"Sonnet"},"usage":{"primary":{"usedPercent":0,"windowMinutes":300,"resetsAt":"2099-01-01T00:00:00Z"},"secondary":{"usedPercent":6,"windowMinutes":10080,"resetDescription":"Resets in 2d 8h"},"tertiary":{"usedPercent":42,"windowMinutes":10080,"resetDescription":"Resets in 2d 8h"}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","source":"oauth","rateWindowLabels":{"primary":"Session"},"usage":{"primary":{"usedPercent":24,"windowMinutes":43200,"resetDescription":"Resets in 20d 21h"},"secondary":null,"tertiary":null}}]'
elif [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","source":"offline","diagnostic":"Live Antigravity usage is unavailable; showing offline data. Signed out.","usage":{"primary":null,"secondary":null,"tertiary":null}}]'
fi''')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id = {row['id']: row for row in json.loads(proc.stdout)['providers']}
        self.assertEqual(len(by_id['claude']['windows']), 2)
        self.assertEqual(
            [(w['window'], w['remaining']) for w in by_id['claude']['windows']],
            [('5h', 100), ('7d', 94)],
        )
        self.assertEqual(by_id['claude']['windows'][1]['reset'], 'in 2d 8h')
        self.assertEqual((by_id['claude']['window'], by_id['claude']['remaining']), ('5h', 100))

        self.assertEqual(
            by_id['codex']['windows'],
            [{'window': '30d', 'remaining': 76, 'reset': 'in 20d 21h'}],
        )
        self.assertEqual((by_id['codex']['window'], by_id['codex']['remaining']), ('30d', 76))
        self.assertEqual(by_id['antigravity']['windows'], [])

        # Disambiguate equal-duration windows and fall back to rateWindowLabels when windowMinutes is absent.
        self.script('codexbar', '''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","rateWindowLabels":{"primary":"Claude","secondary":"Gemini"},"usage":{"primary":{"usedPercent":10,"windowMinutes":300},"secondary":{"usedPercent":30,"windowMinutes":300}}}]'
elif [[ "$*" == *"--provider claude"* ]]; then
  printf '[{"provider":"claude","rateWindowLabels":{"primary":"Session","secondary":"Weekly"},"usage":{"primary":{"usedPercent":true},"secondary":{"usedPercent":12,"resetDescription":"in 3d"}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","usage":{"primary":{"usedPercent":15,"windowMinutes":10080,"resetsAt":"2026-01-01T00:00:00Z"}}}]'
fi''')
        proc2 = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                               CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id2 = {row['id']: row for row in json.loads(proc2.stdout)['providers']}
        self.assertEqual(
            [(w['window'], w['remaining']) for w in by_id2['antigravity']['windows']],
            [('Claude 5h', 90), ('Gemini 5h', 70)],
        )
        self.assertEqual(
            by_id2['claude']['windows'],
            [{'window': 'Weekly', 'remaining': 88, 'reset': 'in 3d'}],
        )

        # --no-quota emits empty windows lists for every provider.
        proc_quick = subprocess.run([str(HUB_STATUS), '--no-quota'], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                                    CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        self.assertTrue(all(row['windows'] == [] for row in json.loads(proc_quick.stdout)['providers']))

        # Cover tertiary-only fallback, reversed slot ordering, unlabeled duplicates, and huge ints.
        huge_int = 10 ** 400
        self.script('codexbar', f'''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{{"provider":"antigravity","usage":{{"primary":null,"secondary":null,"tertiary":{{"usedPercent":22,"windowMinutes":10080,"resetDescription":"in 4d"}}}}}}]'
elif [[ "$*" == *"--provider claude"* ]]; then
  printf '[{{"provider":"claude","usage":{{"primary":{{"usedPercent":6,"windowMinutes":10080}},"secondary":{{"usedPercent":0,"windowMinutes":300}}}}}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{{"provider":"codex","usage":{{"primary":{{"usedPercent":{huge_int},"windowMinutes":300}},"secondary":{{"usedPercent":10,"windowMinutes":300}}}}}}]'
fi''')
        proc3 = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                               CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id3 = {row['id']: row for row in json.loads(proc3.stdout)['providers']}
        self.assertEqual(
            by_id3['antigravity']['windows'],
            [{'window': '7d', 'remaining': 78, 'reset': 'in 4d'}],
        )
        self.assertEqual(
            [(w['window'], w['remaining']) for w in by_id3['claude']['windows']],
            [('5h', 100), ('7d', 94)],
        )
        self.assertEqual((by_id3['claude']['window'], by_id3['claude']['remaining']), ('5h', 100))
        self.assertEqual(
            [(w['window'], w['remaining']) for w in by_id3['codex']['windows']],
            [('5h', 90)],
        )

        # Equal-duration windows without rateWindowLabels keep duplicate duration labels.
        self.script('codexbar', '''if [[ "$*" == *"--provider claude"* ]]; then
  printf '[{"provider":"claude","usage":{"primary":{"usedPercent":10,"windowMinutes":300},"secondary":{"usedPercent":20,"windowMinutes":300}}}]'
else
  printf '[{"provider":"other","usage":{"primary":null,"secondary":null}}]'
fi''')
        proc4 = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                               CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id4 = {row['id']: row for row in json.loads(proc4.stdout)['providers']}
        self.assertEqual(
            [(w['window'], w['remaining']) for w in by_id4['claude']['windows']],
            [('5h', 90), ('5h', 80)],
        )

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

        # CodexBar 0.88.3 offline diagnostic advises `agy login`.
        self.script('codexbar', '''if [[ "$*" == *"--provider antigravity"* ]]; then
  printf '[{"provider":"antigravity","source":"offline","diagnostic":"Live Antigravity usage is unavailable; showing offline data. Antigravity CLI is signed out. Run agy login in a terminal, then refresh.","usage":{"primary":null,"secondary":null,"tertiary":null,"extraRateWindows":[{"title":"Offline · 3 conversations","usageKnown":false,"window":{"usedPercent":0}}]}}]'
elif [[ "$*" == *"--provider codex"* ]]; then
  printf '[{"provider":"codex","source":"oauth","usage":{"primary":{"usedPercent":24,"windowMinutes":43200}}}]'
fi''')
        proc2 = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                               CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        by_id2 = {row['id']: row for row in json.loads(proc2.stdout)['providers']}
        self.assertIsNone(by_id2['antigravity']['remaining'])
        self.assertEqual(
            by_id2['antigravity']['error'],
            'Antigravity CLI is signed out. Run agy login in a terminal, then refresh.',
        )
        self.assertEqual(by_id2['codex']['remaining'], 76)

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

    def test_grokbot_launches_toggles_and_rejects_cli_cleanly(self):
        cold = self.run_app('--provider', 'grokbot', TEST_CLASS='grok-bot', TEST_WORKSPACE='ai')
        self.assertIn(f'launch:app -- {self.bin / "desktop"}', cold)
        self.assertIn('grok-bot', cold)

        self.log.write_text('')
        switch_focus = self.run_app(
            '--provider', 'grokbot', '--focus',
            TEST_VISIBLE='true', TEST_ACTIVE_CLASS='antigravity-app',
            TEST_CLASS='grok-bot', TEST_WORKSPACE='ai',
        )
        self.assertNotIn('launch:', switch_focus)
        self.assertIn('hl.dsp.focus', switch_focus)
        self.assertIn('grok-bot', switch_focus)

        self.log.write_text('')
        toggle = self.run_app(
            '--provider', 'grokbot',
            TEST_VISIBLE='true', TEST_ACTIVE_CLASS='grok-bot',
            TEST_CLASS='grok-bot', TEST_WORKSPACE='ai',
        )
        self.assertIn('toggle_special("ai")', toggle)

        # --cli notifies once and exits 127 without launching Ghostty.
        self.log.write_text('')
        cli_proc = subprocess.run(
            [str(APP), '--provider', 'grokbot', '--cli'],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(cli_proc.returncode, 127)
        cli_log = self.log.read_text()
        self.assertEqual(cli_log.count('notify:'), 1)
        self.assertIn('sin CLI', cli_log)
        self.assertNotIn('ghostty', cli_log)

        # Missing desktop runtime notifies once and exits 127 without CLI fallback.
        self.log.write_text('')
        self.clients.write_text('[]')
        missing_proc = subprocess.run(
            [str(APP), '--provider', 'grokbot'],
            env=dict(self.env, GROKBOT_RUNTIME=str(self.home / 'missing')),
            capture_output=True, text=True,
        )
        self.assertEqual(missing_proc.returncode, 127)
        missing_log = self.log.read_text()
        self.assertEqual(missing_log.count('notify:'), 1)
        self.assertIn('Desktop no está instalado', missing_log)
        self.assertNotIn('ghostty', missing_log)

    def test_ai_hub_status_supports_grokbot_without_querying_codexbar_for_it(self):
        cfg = self.home / '.config/codexbar/config.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({
            'providers': [
                {'id': 'antigravity', 'enabled': True},
                {'id': 'codex', 'enabled': True},
                {'id': 'claude', 'enabled': False},
                {'id': 'grokbot', 'enabled': True},
            ]
        }))
        self.script('codexbar', '''printf '%s\\n' "$*" >> "$TEST_LOG"
if [[ "$*" == *"--provider grokbot"* ]]; then exit 99; fi
printf '[{"provider":"ok","usage":{"primary":{"usedPercent":10,"windowMinutes":300}}}]'
''')
        self.provider('set', 'grokbot')
        proc = subprocess.run([str(HUB_STATUS)], env=dict(self.env, CODEXBAR_CONFIG=str(cfg),
                              CODEXBAR_BIN=str(self.bin / 'codexbar')), capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertEqual(data['active'], 'grokbot')
        self.assertEqual(data['label'], 'Grok Bot')
        self.assertEqual(data['short'], 'GRK')
        self.assertEqual([row['id'] for row in data['providers']], ['antigravity', 'claude', 'codex'])
        self.assertNotIn('--provider grokbot', self.log.read_text())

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

    def test_ai_hub_refresh_coalescing_and_loading_state(self):
        bar_path = ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/bar.luau'
        panel_path = ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/panel.luau'
        bar_src = bar_path.read_text(encoding='utf-8')
        panel_src = panel_path.read_text(encoding='utf-8')
        for marker in (
            'ai_hub.refreshing',
            'value.invalidate == true',
            'value.force == true',
            'started == false',
            'refreshError',
            'Status refresh timed out',
            'Status refresh failed',
        ):
            self.assertIn(marker, bar_src)
        for marker in (
            'ai_hub.refreshing',
            'Refreshing…',
            'refreshError',
            'requestRefresh(false, nil, true)',
            'requestRefresh(false, nil, false, true)',
        ):
            self.assertIn(marker, panel_src)

    @unittest.skipUnless(shutil.which('lua'), 'lua runtime required')
    def test_ai_hub_lua_refresh_state_machine(self):
        bar_path = ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/bar.luau'
        panel_path = ROOT / 'home/dot_local/share/noctalia/plugins/ai-hub/panel.luau'
        lua_bin = shutil.which('lua')
        harness = r'''
local barPath, panelPath = arg[1], arg[2]
local state = {}
local watchers = {}
local asyncQueue = {}
local rejectNextAsync = false
local lastPanelTree = nil
local lastBarTree = nil
local lastTooltip = nil
local barIsVertical = false
local payloads = {}

local function clone(v)
	if type(v) ~= "table" then return v end
	local out = {}
	for k, item in pairs(v) do out[k] = clone(item) end
	return out
end

local function makeUi()
	local function node(kind)
		return function(props, children)
			return { kind = kind, props = props or {}, children = children or {} }
		end
	end
	return setmetatable({}, { __index = function(_, k) return node(k) end })
end

local function hasText(node, target)
	if type(node) ~= "table" then return false end
	if node.props and node.props.text == target then return true end
	for _, child in ipairs(node.children or {}) do
		if hasText(child, target) then return true end
	end
	return false
end

local function findButton(node, onClick)
	if type(node) ~= "table" then return nil end
	if node.kind == "button" and node.props and node.props.onClick == onClick then
		return node
	end
	for _, child in ipairs(node.children or {}) do
		local found = findButton(child, onClick)
		if found ~= nil then return found end
	end
	return nil
end

local function countKind(node, targetKind)
	if type(node) ~= "table" then return 0 end
	local total = node.kind == targetKind and 1 or 0
	for _, child in ipairs(node.children or {}) do
		total = total + countKind(child, targetKind)
	end
	return total
end

local function findByKey(node, key)
	if type(node) ~= "table" then return nil end
	if node.props and node.props.key == key then return node end
	for _, child in ipairs(node.children or {}) do
		local found = findByKey(child, key)
		if found ~= nil then return found end
	end
	return nil
end

local function tooltipValue(items, key)
	for _, item in ipairs(items or {}) do
		if item.key == key then return item.value end
	end
	return nil
end

local function findLabel(node, targetText)
	if type(node) ~= "table" then return nil end
	if node.kind == "label" and node.props and node.props.text == targetText then
		return node
	end
	for _, child in ipairs(node.children or {}) do
		local found = findLabel(child, targetText)
		if found ~= nil then return found end
	end
	return nil
end

local function findRow(data, id)
	for _, row in ipairs(data.providers or {}) do
		if row.id == id then return row end
	end
	return nil
end

local function makeNoctalia()
	return {
		getConfig = function() return 180 end,
		setUpdateInterval = function() end,
		togglePanel = function() end,
		notifyError = function() error("unexpected notifyError") end,
		runAsync = function(cmd, cb, timeoutMs)
			if rejectNextAsync then
				return false
			end
			asyncQueue[#asyncQueue + 1] = { cmd = cmd, cb = cb, timeoutMs = timeoutMs }
			return true
		end,
		json = {
			decode = function(s) return clone(payloads[s]) end,
		},
		state = {
			get = function(k) return clone(state[k]) end,
			set = function(k, v)
				state[k] = clone(v)
				for _, fn in ipairs(watchers[k] or {}) do
					fn(clone(v))
				end
			end,
			watch = function(k, fn)
				watchers[k] = watchers[k] or {}
				watchers[k][#watchers[k] + 1] = fn
			end,
		},
	}
end

local noctalia = makeNoctalia()
local barEnv = setmetatable({
	noctalia = noctalia,
	ui = makeUi(),
	barWidget = {
		isVertical = function() return barIsVertical end,
		render = function(tree) lastBarTree = tree end,
		setTooltip = function(items) lastTooltip = items end,
	},
}, { __index = _G })

local panelEnv = setmetatable({
	noctalia = noctalia,
	ui = makeUi(),
	panel = {
		render = function(tree) lastPanelTree = tree end,
		close = function() end,
	},
}, { __index = _G })

local function snap(claudeRemaining, agy)
	return {
		active = "t3code",
		providers = {
			agy,
			{ id = "claude", label = "Claude", enabled = true, remaining = claudeRemaining, window = "5h", reset = "in 1h", error = "" },
		},
	}
end

payloads.s1 = snap(89, { id = "antigravity", label = "Antigravity", enabled = false, remaining = nil, window = "", reset = "", error = "" })
payloads.s2_stale = snap(89, { id = "antigravity", label = "Antigravity", enabled = false, remaining = nil, window = "", reset = "", error = "" })
local agyErr = "Antigravity CLI is signed out. Run agy login in a terminal, then refresh."
payloads.s3 = snap(89, { id = "antigravity", label = "Antigravity", enabled = true, remaining = nil, window = "", reset = "", error = agyErr })
payloads.s4 = snap(88, { id = "antigravity", label = "Antigravity", enabled = true, remaining = nil, window = "", reset = "", error = "" })
payloads.s5 = snap(87, { id = "antigravity", label = "Antigravity", enabled = true, remaining = nil, window = "", reset = "", error = "" })

local barChunk, barErr = loadfile(barPath, "t", barEnv)
assert(barChunk, barErr)
barChunk()
local panelChunk, panelErr = loadfile(panelPath, "t", panelEnv)
assert(panelChunk, panelErr)
panelChunk()

-- 0. Initial load failure shows timeout error instead of staying on "Loading…".
assert(#asyncQueue == 1, "expected 1 startup request")
assert(asyncQueue[1].cmd == "timeout 30s ai-hub-status")
assert(state["ai_hub.refreshing"] == true)
panelEnv.onOpen()
assert(#asyncQueue == 1, "onOpen should coalesce onto in-flight full refresh")
assert(hasText(lastPanelTree, "Loading AI provider status…"))
local refreshBtn = findButton(lastPanelTree, "onRefresh")
assert(refreshBtn ~= nil and refreshBtn.props.glyph == "loader-2" and refreshBtn.props.tooltip == "Refreshing…")
asyncQueue[1].cb({ exitCode = 124, stdout = "" })
assert(state["ai_hub.refreshing"] == false)
assert(state["ai_hub.data"].refreshError == "Status refresh timed out")
assert(hasText(lastPanelTree, "Status refresh timed out"))
assert(not hasText(lastPanelTree, "Loading AI provider status…"))

-- 1 & 2. Refresh while error is shown updates header button and coalesces onOpen.
panelEnv.onRefresh()
assert(#asyncQueue == 2)
assert(state["ai_hub.refreshing"] == true)
refreshBtn = findButton(lastPanelTree, "onRefresh")
assert(refreshBtn ~= nil and refreshBtn.props.glyph == "loader-2" and refreshBtn.props.tooltip == "Refreshing…")
panelEnv.onOpen()
assert(#asyncQueue == 2, "onOpen should coalesce onto in-flight full refresh")
asyncQueue[2].cb({ exitCode = 0, stdout = "s1" })
assert(state["ai_hub.data"].active == "t3code")
assert(findRow(state["ai_hub.data"], "claude").remaining == 89)
assert(state["ai_hub.refreshing"] == false)
refreshBtn = findButton(lastPanelTree, "onRefresh")
assert(refreshBtn ~= nil and refreshBtn.props.glyph == "refresh" and refreshBtn.props.tooltip == "Refresh")

-- 3. Toggle Antigravity while request #3 is in flight shows Refreshing…, invalidates #3, queues #4.
panelEnv.onRefresh()
assert(#asyncQueue == 3)
local req3 = asyncQueue[3]
assert(state["ai_hub.refreshing"] == true)

panelEnv.onToggleAntigravity()
assert(#asyncQueue == 4)
assert(asyncQueue[4].cmd == "codexbar config enable --provider antigravity --json")
asyncQueue[4].cb({ exitCode = 0, stdout = "" })
assert(hasText(lastPanelTree, "Refreshing…"), "expected Refreshing… after enabling")
assert(not hasText(lastPanelTree, "Enabled"), "must not flash Enabled after enabling")

-- Reopening the panel again must not invalidate the queued post-toggle refresh.
panelEnv.onOpen()
req3.cb({ exitCode = 0, stdout = "s2_stale" })
assert(findRow(state["ai_hub.data"], "antigravity").enabled == true, "stale request #3 must be discarded")
assert(#asyncQueue == 5, "expected queued request #4 to start")
local req4 = asyncQueue[5]
assert(req4.cmd == "timeout 30s ai-hub-status")
req4.cb({ exitCode = 0, stdout = "s3" })
assert(hasText(lastPanelTree, agyErr), "expected exact Antigravity signed-out diagnostic")
assert(state["ai_hub.refreshing"] == false)

-- 4. Clicking Refresh while #5 is in flight lets #5 apply, then runs follow-up #6.
panelEnv.onRefresh()
assert(#asyncQueue == 6)
local req5 = asyncQueue[6]
panelEnv.onRefresh()
assert(#asyncQueue == 6, "force refresh should wait for #5 instead of overlapping")
req5.cb({ exitCode = 0, stdout = "s4" })
assert(findRow(state["ai_hub.data"], "claude").remaining == 88, "request #5 must still apply")
assert(#asyncQueue == 7, "expected follow-up request #6")
asyncQueue[7].cb({ exitCode = 0, stdout = "s5" })
assert(findRow(state["ai_hub.data"], "claude").remaining == 87)
assert(state["ai_hub.refreshing"] == false)

-- 5. Timeout (exit 124) marks blank enabled rows as timed out without wiping healthy rows.
noctalia.state.set("ai_hub.data", snap(89, { id = "antigravity", label = "Antigravity", enabled = true, remaining = nil, window = "", reset = "", error = "" }))
panelEnv.onRefresh()
assert(#asyncQueue == 8)
asyncQueue[8].cb({ exitCode = 124, stdout = "" })
assert(findRow(state["ai_hub.data"], "antigravity").error == "Status refresh timed out")
assert(findRow(state["ai_hub.data"], "claude").remaining == 89)
assert(hasText(lastPanelTree, "Status refresh timed out"))
assert(state["ai_hub.refreshing"] == false)

-- 6. runAsync returning false clears flags, surfaces error, and allows subsequent refreshes.
noctalia.state.set("ai_hub.data", snap(89, { id = "antigravity", label = "Antigravity", enabled = true, remaining = nil, window = "", reset = "", error = "" }))
rejectNextAsync = true
panelEnv.onRefresh()
assert(#asyncQueue == 8, "rejected runAsync must not queue a callback")
assert(state["ai_hub.refreshing"] == false)
assert(findRow(state["ai_hub.data"], "antigravity").error == "Status refresh failed")
assert(hasText(lastPanelTree, "Status refresh failed"))
rejectNextAsync = false
panelEnv.onRefresh()
assert(#asyncQueue == 9, "subsequent refresh must start after runAsync rejection")
assert(state["ai_hub.refreshing"] == true)
asyncQueue[9].cb({ exitCode = 0, stdout = "s3" })
assert(state["ai_hub.refreshing"] == false)

-- 7. Multi-window (5h + 7d) and single-window (30d) rendering in panel, bar, and tooltip.
local multiSnap = {
	active = "claude",
	providers = {
		{
			id = "claude",
			label = "Claude",
			enabled = true,
			remaining = 100,
			window = "5h",
			reset = "in 4h 57m",
			windows = {
				{ window = "5h", remaining = 100, reset = "in 4h 57m" },
				{ window = "7d", remaining = 94, reset = "in 2d 8h" },
			},
			error = "",
		},
		{
			id = "codex",
			label = "Codex",
			enabled = true,
			remaining = 76,
			window = "30d",
			reset = "in 20d 21h",
			windows = {
				{ window = "30d", remaining = 76, reset = "in 20d 21h" },
			},
			error = "",
		},
	},
}
barIsVertical = false
noctalia.state.set("ai_hub.data", multiSnap)
local claudeCard = findByKey(lastPanelTree, "ai-card-claude")
assert(claudeCard ~= nil and countKind(claudeCard, "progress") == 2, "expected 2 progress bars for Claude")
assert(hasText(claudeCard, "5h") and hasText(claudeCard, "100% left") and hasText(claudeCard, "Resets in 4h 57m"))
assert(hasText(claudeCard, "7d") and hasText(claudeCard, "94% left") and hasText(claudeCard, "Resets in 2d 8h"))
local resetLabel = findLabel(claudeCard, "Resets in 4h 57m")
assert(resetLabel ~= nil and resetLabel.props.maxWidth == 210 and resetLabel.props.textAlign == "end",
	"expected reset label to bound maxWidth and end-align")
local codexCard = findByKey(lastPanelTree, "ai-card-codex")
assert(codexCard ~= nil and countKind(codexCard, "progress") == 1, "expected 1 progress bar for Codex Free")
assert(hasText(codexCard, "30d") and hasText(codexCard, "76% left") and hasText(codexCard, "Resets in 20d 21h"))
assert(countKind(lastBarTree, "progress") == 2, "expected 2 mini bars in horizontal bar for dual-window active provider")
assert(hasText(lastBarTree, "5h 100% · 7d 94%"))
assert(tooltipValue(lastTooltip, "Claude") == "5h 100% · 7d 94% left")
assert(tooltipValue(lastTooltip, "Codex") == "30d 76% left")

-- Long dual-window labels omit labels on the horizontal bar while keeping them in the tooltip.
local longLabelSnap = {
	active = "antigravity",
	providers = {
		{
			id = "antigravity",
			label = "Antigravity",
			enabled = true,
			remaining = 90,
			window = "Claude 5h",
			reset = "in 1h",
			windows = {
				{ window = "Claude 5h", remaining = 90, reset = "in 1h" },
				{ window = "Gemini 5h", remaining = 70, reset = "in 2h" },
			},
			error = "",
		},
	},
}
noctalia.state.set("ai_hub.data", longLabelSnap)
assert(hasText(lastBarTree, "90% · 70%"))
assert(tooltipValue(lastTooltip, "Antigravity") == "Claude 5h 90% · Gemini 5h 70% left")

-- applyRefreshError must preserve a row that has windows even when top-level remaining is nil.
local windowsOnlySnap = {
	active = "claude",
	providers = {
		{
			id = "claude",
			label = "Claude",
			enabled = true,
			remaining = nil,
			window = "",
			reset = "",
			windows = {
				{ window = "5h", remaining = 85, reset = "in 2h" },
			},
			error = "",
		},
	},
}
noctalia.state.set("ai_hub.data", windowsOnlySnap)
local beforeErr = #asyncQueue
panelEnv.onRefresh()
assert(#asyncQueue == beforeErr + 1)
asyncQueue[#asyncQueue].cb({ exitCode = 124, stdout = "" })
assert((findRow(state["ai_hub.data"], "claude").error or "") == "", "windows-only row must not receive refresh error")

noctalia.state.set("ai_hub.data", multiSnap)
barIsVertical = true
barEnv.onConfigChanged()
assert(countKind(lastBarTree, "progress") == 2, "expected 2 stacked bars in vertical bar")
assert(hasText(lastBarTree, "100%") and hasText(lastBarTree, "94%"))

barIsVertical = false
local codexActive = clone(multiSnap)
codexActive.active = "codex"
noctalia.state.set("ai_hub.data", codexActive)
assert(countKind(lastBarTree, "progress") == 1, "expected 1 progress bar for single-window active provider")
assert(hasText(lastBarTree, "30d 76%"))

-- 8. Disabling Claude clears row.windows so stale meters do not remain.
local beforeToggle = #asyncQueue
panelEnv.onToggleClaude()
assert(#asyncQueue == beforeToggle + 1)
assert(asyncQueue[#asyncQueue].cmd == "codexbar config disable --provider claude --json")
asyncQueue[#asyncQueue].cb({ exitCode = 0, stdout = "" })
claudeCard = findByKey(lastPanelTree, "ai-card-claude")
assert(claudeCard ~= nil and countKind(claudeCard, "progress") == 0, "expected 0 progress bars after disabling Claude")
assert(hasText(claudeCard, "Disabled in CodexBar"))
assert(#(findRow(state["ai_hub.data"], "claude").windows or {}) == 0)

-- 9. Grok Bot switches provider, renders GRK on the bar, and disables the CLI action button.
local cliBtn = findButton(lastPanelTree, "onOpenCli")
assert(cliBtn ~= nil and cliBtn.props.enabled == true, "CLI button should be enabled for non-Grok Bot providers")
local beforeGrok = #asyncQueue
panelEnv.onSelectGrokBot()
assert(#asyncQueue == beforeGrok + 1)
assert(asyncQueue[#asyncQueue].cmd == "ai-provider set grokbot")
asyncQueue[#asyncQueue].cb({ exitCode = 0, stdout = "" })
assert(state["ai_hub.data"].active == "grokbot")
assert(hasText(lastBarTree, "GRK"))
cliBtn = findButton(lastPanelTree, "onOpenCli")
assert(cliBtn ~= nil and cliBtn.props.enabled == false, "CLI button should be disabled when Grok Bot is active")
print("LUA_HARNESS_OK")
'''
        proc = subprocess.run(
            [lua_bin, '-', str(bar_path), str(panel_path)],
            input=harness,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn('LUA_HARNESS_OK', proc.stdout)


if __name__ == '__main__':
    unittest.main()
