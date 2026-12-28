#!/usr/bin/env python3
"""Install, inspect or remove agent-browser-terminal on a Linux machine in a tailnet. Standard library only."""
import argparse
import copy
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = Path(__file__).resolve().parent
UNITS = ('', '-browser', '-egress')   # web page; browser container (on demand); its filtering proxy (with the browser)
# What install.py itself needs to remember; the server's settings are in abt/config.py.
DEFAULTS = {'https_port': 9443, 'allow': None, 'allow_device': [], 'only_device': [], 'dir': [], 'start_url': [], 'allow_private': [],
            'lang': 'zh-TW', 'idle_seconds': 300, 'agent_start_if': '', 'pi_confirm': 'on',
            'show_port': 9453}


class InstallError(Exception):
    pass


def run(*command, check=True, **kwargs):
    result = subprocess.run([str(part) for part in command], capture_output=True, text=True, **kwargs)
    if check and result.returncode:
        raise InstallError('%s 失敗：%s' % (' '.join(map(str, command[:4])), (result.stderr or result.stdout).strip()[-2000:]))
    return result


# ---- what the machine has ---------------------------------------------------------------------

def find_tools():
    if not sys.platform.startswith('linux'):
        raise InstallError('目前只支援 Linux（瀏覽器容器需要 Linux 的 Docker 與 systemd）。')
    if sys.version_info < (3, 12):
        raise InstallError('需要 Python 3.12 以上。')
    missing = [name for name in ('tmux', 'tailscale', 'docker', 'systemctl') if not shutil.which(name)]
    if missing:
        raise InstallError('缺少 %s，安裝方式請見 README。' % '、'.join(missing))
    if run('systemctl', '--user', 'show-environment', check=False).returncode:
        raise InstallError('無法使用 systemd 使用者服務。請直接以這個使用者登入（SSH 或桌面），不要用 su／sudo 切換過來。')


def find_docker():
    """How this user reaches Docker: directly, or through passwordless sudo."""
    for command in (['docker'], ['sudo', '-n', 'docker']):
        result = run(*command, 'info', '-f', '{{json .SecurityOptions}}', check=False)
        if result.returncode == 0 and result.stdout.strip().startswith(('[', 'null')):
            if 'rootless' in result.stdout:
                raise InstallError('不支援 rootless Docker（容器內外的使用者編號不同，讀不到共用檔案）。')
            return command
    raise InstallError('無法使用 Docker。請執行 sudo usermod -aG docker %s，重新登入後再試。\n'
                       '（docker 群組的權限等同 root，請只在自己的機器上這樣做。）' % getpass.getuser())


def identity(status):
    """This machine's MagicDNS name and its owner's login (None for a tagged machine)."""
    if status.get('BackendState') != 'Running':
        raise InstallError('Tailscale 尚未連線，請先執行 sudo tailscale up。')
    node = status['Self']
    host = (node.get('DNSName') or '').rstrip('.')
    if not host or not (status.get('CurrentTailnet') or {}).get('MagicDNSEnabled'):
        raise InstallError('這個 tailnet 尚未啟用 MagicDNS，請開啟後再試：https://login.tailscale.com/admin/dns')
    if host not in (status.get('CertDomains') or []):
        raise InstallError('這個 tailnet 尚未啟用 HTTPS 憑證，請在同一頁按 Enable HTTPS 後再試：https://login.tailscale.com/admin/dns')
    if node.get('Tags'):
        return host, None
    return host, ((status.get('User') or {}).get(str(node['UserID'])) or {}).get('LoginName')


def tailnet():
    return identity(json.loads(run('tailscale', 'status', '--json').stdout))


# ---- tailscale serve --------------------------------------------------------------------------

def route(host, port, target):
    return '%s:%d' % (host, port), {'Handlers': {'/': {'Proxy': target}}}


def route_state(config, host, port, target=None):
    """'free' or 'ours'; anything else on the port, or a public Funnel, is refused."""
    key, handler = route(host, port, target)
    if (config.get('AllowFunnel') or {}).get(key):
        raise InstallError('HTTPS %d 已透過 Funnel 公開到網際網路，拒絕在上面提供終端。' % port)
    listener = (config.get('TCP') or {}).get(str(port))
    current = (config.get('Web') or {}).get(key)
    if listener is None and current is None:
        return 'free'
    if target and listener == {'HTTPS': True} and current == handler:
        return 'ours'
    raise InstallError('HTTPS %d 已有其他 tailscale serve 設定，請用 --https-port 換一個。' % port)


def expected_routes(config, host, port, target):
    key, handler = route(host, port, target)
    result = copy.deepcopy(config)
    result.setdefault('TCP', {})[str(port)] = {'HTTPS': True}
    result.setdefault('Web', {})[key] = handler
    return result


def change_serve(*arguments):
    command = ['tailscale', 'serve', *arguments]
    result = run(*command, check=False, stdin=subprocess.DEVNULL)
    if result.returncode and 'denied' in (result.stderr + result.stdout).lower():
        # Without `tailscale set --operator`, only root may change serve; the rest never needs it.
        print('修改 tailscale serve 需要管理員權限：sudo %s' % ' '.join(command), flush=True)
        if subprocess.call(['sudo', *command], stdout=subprocess.DEVNULL):
            raise InstallError('無法修改 tailscale serve。')
    elif result.returncode:
        raise InstallError('tailscale serve 失敗：%s' % (result.stderr or result.stdout).strip())


def serve_config():
    return json.loads(run('tailscale', 'serve', 'status', '--json').stdout or '{}')


def close_route(host, port, target):
    try:
        if route_state(serve_config(), host, port, target) == 'ours':
            change_serve('--https=%d' % port, 'off')
    except InstallError as error:
        print('保留 tailscale serve 設定：%s' % error)


# ---- services ---------------------------------------------------------------------------------

def runtime_dir(name):
    return Path.home() / '.local/share' / name


def state_dir(name):
    return Path.home() / '.local/state' / name


def unit_path(name, part):
    return Path.home() / '.config/systemd/user' / (name + part + '.service')


def backend(name):
    return 'unix:%s' % (state_dir(name) / 'run/web.sock')


def quote(value):
    return '"%s"' % str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '$$')


def units(name, docker):
    runtime, state = runtime_dir(name), state_dir(name)
    python = runtime / '.venv/bin/python'
    sock = state / 'run/web.sock'
    line = lambda *words: ' '.join(map(quote, words))   # noqa: E731
    container = name + '-browser'
    search = ':'.join(dict.fromkeys([str(Path.home() / '.local/bin'), *(str(Path(shutil.which(t)).parent) for t in ('tmux', 'tailscale', docker[0])),
                                     '/usr/local/bin', '/usr/bin', '/bin']))
    common = ['WorkingDirectory=%s' % str(runtime).replace('%', '%%'), 'Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1',
              'Environment=%s' % quote('PATH=' + search)]
    return {
        '': ['[Unit]', 'Description=%s: web terminal and shared browser (tailnet only)' % name, '', '[Service]', *common,
             'ExecStartPre=%s' % line('/usr/bin/rm', '-f', sock),
             'ExecStart=%s' % line(python, '-m', 'uvicorn', 'abt.app:app', '--uds', sock, '--ws', 'websockets-sansio',
                                   '--no-access-log', '--no-proxy-headers', '--log-level', 'warning'),
             'Restart=on-failure', 'RestartSec=3', 'KillMode=mixed', '', '[Install]', 'WantedBy=default.target', ''],
        '-browser': ['[Unit]', 'Description=%s: browser container (started on demand, stops when idle)' % name,
                     'Wants=%s-egress.service' % name, 'After=%s-egress.service' % name, '', '[Service]', *common,
                     'ExecStartPre=-%s' % line(shutil.which(docker[0]), *docker[1:], 'rm', '-f', container),
                     'ExecStart=%s' % line(python, '-m', 'abt.run'),
                     'ExecStop=-%s' % line(shutil.which(docker[0]), *docker[1:], 'stop', '-t', '15', container),
                     'Restart=on-failure', 'RestartSec=5', 'KillMode=mixed', ''],
        '-egress': ['[Unit]', "Description=%s: the browser container's only way out (public sites only)" % name, 'StopWhenUnneeded=yes',
                    '', '[Service]', *common, 'ExecStart=%s' % line(python, '-m', 'abt.egress'), 'Restart=always', 'RestartSec=3', ''],
    }


def probe(name):
    """Whether the page answers at all; without tailscale's headers it answers 403."""
    connection = http.client.HTTPConnection('localhost', timeout=5)
    try:
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.connect(str(state_dir(name) / 'run/web.sock'))
        connection.request('GET', '/api/config')
        return connection.getresponse().status in (200, 403)
    except OSError:
        return False
    finally:
        connection.close()


def fetch(url, timeout=60):
    """The first request makes Tailscale obtain the certificate, which can take a while."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError as error:
        return str(getattr(error, 'reason', error))


def image_name(name):
    """Named after its content, so that an unchanged container is not built again."""
    digest = hashlib.sha256()
    for part in ('Dockerfile', 'container.mjs'):
        digest.update((REPO / 'container' / part).read_bytes())
    return '%s:%s' % (name, digest.hexdigest()[:12])


def build_image(docker, image, rebuild):
    if not rebuild and run(*docker, 'image', 'inspect', image, check=False).returncode == 0:
        return
    print('建立瀏覽器容器映像（第一次約需數分鐘，約 1 GB）…', flush=True)
    run(*docker, 'build', *(['--pull', '--no-cache'] if rebuild else []), '-t', image, REPO / 'container')


# ---- commands ---------------------------------------------------------------------------------

def who(options):
    if options['only_device']:
        return '%s，只限 %s' % ('、'.join(options['allow']), '、'.join(options['only_device']))
    return '%s 的個人裝置%s' % ('、'.join(options['allow']), ''.join('，以及 ' + d for d in options['allow_device']))


def load_options(name):
    receipt = runtime_dir(name) / 'install.json'
    return {**DEFAULTS, **json.loads(receipt.read_text(encoding='utf-8'))} if receipt.is_file() else None


def choose_options(args, saved, owner):
    """Command line first, then the previous install, then defaults."""
    options = {**DEFAULTS, **(saved or {})}
    for key in DEFAULTS:
        if key != 'allow' and getattr(args, key) is not None:
            options[key] = getattr(args, key)
    if args.allow:
        options['allow'] = args.allow
    elif options['allow'] is None:
        if not owner:
            raise InstallError('這台機器使用 tag，沒有擁有者帳號；請用 --allow 帳號 指定誰能使用。')
        options['allow'] = [owner]
    for item in options['allow_private']:
        if not re.fullmatch(r'[^\s:/]+:\d{1,5}', item):
            raise InstallError('--allow-private 的格式是 主機:埠，例如 my-nas.%s:443' % 'tailnet.ts.net')
    if options['show_port'] and not 1024 <= options['show_port'] <= 65535:
        raise InstallError('--show-port 要在 1024 到 65535 之間；0 是關閉。')
    try:
        shlex.split(options['agent_start_if'])
    except ValueError:
        raise InstallError('--agent-start-if 的引號沒有成對。')
    options['dir'] = [str(Path(d).expanduser().resolve()) for d in options['dir']]
    for directory in options['dir']:
        if not Path(directory).is_dir():
            raise InstallError('找不到目錄 %s' % directory)
    return {key: options[key] for key in DEFAULTS}


def server_config(name, options, host, docker, image):
    home = str(Path.home())
    label = lambda d: '~' + d[len(home):] if d == home or d.startswith(home + '/') else d   # noqa: E731
    return {'name': name, 'origin': 'https://%s:%d' % (host, options['https_port']), 'allow': options['allow'],
            'allow_device': options['allow_device'], 'only_device': options['only_device'], 'dirs': {label(d): d for d in [home, *options['dir']]},
            'start_urls': options['start_url'], 'allow_private': options['allow_private'], 'idle_seconds': options['idle_seconds'],
            'lang': options['lang'], 'agent_start_if': options['agent_start_if'], 'pi_confirm': options['pi_confirm'],
            'show_port': options['show_port'],
            'docker': docker, 'image': image, 'state': str(state_dir(name))}


def copy_program(runtime):
    for part in ('abt', 'bin', 'container'):
        shutil.rmtree(runtime / part, ignore_errors=True)
        shutil.copytree(REPO / part, runtime / part, ignore=shutil.ignore_patterns('__pycache__'))
    for part in ('index.ts', 'confirm.ts', 'policy.ts', 'show.ts', 'package.json', 'package-lock.json'):
        (runtime / 'pi').mkdir(exist_ok=True)
        shutil.copy2(REPO / 'pi' / part, runtime / 'pi' / part)
    shutil.copy2(REPO / 'requirements.txt', runtime / 'requirements.txt')


def install(args):
    name = args.name
    find_tools()
    host, owner = tailnet()
    docker = find_docker()
    saved = load_options(name)
    options = choose_options(args, saved, owner)
    port, target, runtime, state = options['https_port'], backend(name), runtime_dir(name), state_dir(name)
    route_state(serve_config(), host, port, target)
    if runtime.exists() and saved is None and any(runtime.iterdir()):
        raise InstallError('%s 已存在且不是本程式安裝的，未做任何變更。' % runtime)
    if len(str(state / 'browser/net/proxy.sock').encode()) > 100:
        raise InstallError('家目錄或名稱過長，無法建立 unix socket：%s' % state)
    image = image_name(name)
    build_image(docker, image, args.rebuild)

    for directory in (state, state / 'run'):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / 'install.json').write_text(json.dumps(options, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    copy_program(runtime)
    (runtime / 'config.json').write_text(json.dumps(server_config(name, options, host, docker, image), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    python = runtime / '.venv/bin/python'
    if not python.exists():
        print('建立 Python 環境…', flush=True)
        run(sys.executable, '-m', 'venv', runtime / '.venv')
    run(python, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', runtime / 'requirements.txt')

    for part, lines in units(name, docker).items():
        unit_path(name, part).parent.mkdir(parents=True, exist_ok=True)
        unit_path(name, part).write_text('\n'.join(lines), encoding='utf-8')
    run('systemctl', '--user', 'daemon-reload')
    run('systemctl', '--user', 'stop', name + '-browser.service', check=False)   # picks up the new settings when next used
    run('systemctl', '--user', 'enable', name + '.service')
    run('systemctl', '--user', 'restart', name + '.service')
    for _ in range(50):
        if probe(name):
            break
        time.sleep(.2)
    else:
        raise InstallError('服務沒有正常啟動，尚未變更 tailscale serve：journalctl --user -u %s' % name)

    if saved and saved['https_port'] != port:
        close_route(host, saved['https_port'], target)
    before = serve_config()
    change_serve('--bg', '--yes', '--https=%d' % port, target)
    if serve_config() != expected_routes(before, host, port, target):
        raise InstallError('tailscale serve 設定與預期不同，請檢查：tailscale serve status')
    keep_running()

    print('確認網址（第一次會向 Let’s Encrypt 申請憑證，最多約一分鐘）…', flush=True)
    origin = 'https://%s:%d' % (host, port)
    result = fetch(origin + '/api/config')
    print('\n網址：%s/' % origin)
    print('允許：%s' % who(options))
    if result == 403:
        print('服務已啟動。這台機器本身不在允許的裝置內，請從手機或電腦開啟。')
    elif result != 200:
        print('注意：從這台機器連網址未成功（%s）。稍後再執行 python3 install.py status 確認。' % result)
    print('讓 pi 使用瀏覽器：python3 install.py pi')


def keep_running():
    """User services stop at logout unless lingering is on."""
    user = getpass.getuser()
    if run('loginctl', 'show-user', user, '-p', 'Linger', '--value', check=False).stdout.strip() != 'yes' \
            and run('loginctl', 'enable-linger', user, check=False, stdin=subprocess.DEVNULL).returncode:
        print('注意：登出後服務會停止。要讓它持續執行：sudo loginctl enable-linger %s' % user)


def node_supported(version):
    major, minor, patch = (int(n) for n in re.match(r'v?(\d+)\.(\d+)\.(\d+)', version).groups())
    return (major, minor, patch) >= (26, 13, 1) or (major == 24 and (minor, patch) >= (22, 3))


def install_pi(args):
    runtime = runtime_dir(args.name)
    if load_options(args.name) is None:
        raise InstallError('請先執行 python3 install.py install。')
    missing = [name for name in ('node', 'npm', 'pi') if not shutil.which(name)]
    if missing:
        raise InstallError('PATH 裡找不到 %s。' % '、'.join(missing))
    version = run('node', '--version').stdout.strip()
    if not node_supported(version):
        raise InstallError('Node.js %s 不符合需求：24.22.3 以上的 24.x，或 26.13.1 以上。' % version)
    # pi provides its own packages (the peer dependencies); installing a second copy would only get in the way.
    run('npm', 'ci', '--ignore-scripts', '--omit=peer', '--legacy-peer-deps', '--no-audit', '--no-fund', cwd=runtime / 'pi')
    run('pi', 'install', runtime / 'pi', cwd=Path.home())
    print('已加入 pi（%s）。重新啟動 pi，再請它「打開 example.com 並截圖」。' % os.environ.get('PI_CODING_AGENT_DIR', '~/.pi/agent'))


def uninstall(args):
    name = args.name
    if load_options(name) is None:
        raise InstallError('找不到安裝記錄：%s' % (runtime_dir(name) / 'install.json'))
    options = load_options(name)
    config = json.loads((runtime_dir(name) / 'config.json').read_text(encoding='utf-8'))
    host = config['origin'].split('://', 1)[1].rsplit(':', 1)[0]
    if shutil.which('pi') and (runtime_dir(name) / 'pi/node_modules').exists():
        if run('pi', 'remove', runtime_dir(name) / 'pi', check=False, cwd=Path.home()).returncode:
            print('無法從 pi 移除擴充，請自行執行 pi list 檢查。')
    close_route(host, options['https_port'], backend(name))
    for part in UNITS:
        run('systemctl', '--user', 'disable', '--now', name + part + '.service', check=False)
        unit_path(name, part).unlink(missing_ok=True)
    run('systemctl', '--user', 'daemon-reload', check=False)
    run(*config['docker'], 'image', 'rm', config['image'], check=False)
    shutil.rmtree(runtime_dir(name))
    if args.purge:
        shutil.rmtree(state_dir(name))
        print('已移除，包含瀏覽器的登入資料、截圖和上傳的圖片。tmux sessions 不受影響。')
    else:
        print('已移除。瀏覽器的登入資料、截圖和上傳的圖片還在 %s（要一起刪除請用 --purge）。tmux sessions 不受影響。' % state_dir(name))


def status(args):
    name = args.name
    options = load_options(name)
    if options is None:
        raise InstallError('尚未安裝。')
    host, _ = tailnet()
    origin = 'https://%s:%d' % (host, options['https_port'])
    answer = fetch(origin + '/api/config', timeout=20)
    print('網址：%s/（%s）' % (origin, '正常' if answer in (200, 403) else '沒有回應：%s' % answer))
    print('允許：%s' % who(options))
    print('網頁服務：%s' % ('執行中' if probe(name) else '沒有回應，請看 journalctl --user -u %s' % name))
    active = run('systemctl', '--user', 'is-active', name + '-browser.service', check=False).stdout.strip()
    print('瀏覽器：%s' % {'active': '執行中', 'failed': '啟動失敗，請看 journalctl --user -u %s-browser' % name}.get(active, '未啟動（用到才開）'))
    print('pi 擴充：%s' % ('已安裝' if (runtime_dir(name) / 'pi/node_modules').exists() else '未安裝'))
    recorded = json.loads((runtime_dir(name) / 'config.json').read_text(encoding='utf-8'))['origin']
    if recorded != origin:
        print('注意：這台機器的 MagicDNS 名稱已改變（原本是 %s），請重新執行 python3 install.py install。' % recorded)


def main():
    parser = argparse.ArgumentParser(description='在 tailnet 內提供 tmux 網頁終端，以及和 agent 共用、看得見的瀏覽器。')
    parser.add_argument('command', choices=['install', 'pi', 'status', 'uninstall'])
    parser.add_argument('--https-port', type=int, help='tailnet 上的 HTTPS 埠（預設 9443）')
    parser.add_argument('--allow', action='append', metavar='LOGIN', help='允許的 Tailscale 帳號，可重複；預設只有這台機器的擁有者')
    parser.add_argument('--allow-device', action='append', metavar='NAME', help='另外允許的裝置（MagicDNS 名稱或 tailnet IP），例如 Linux 筆電；可重複')
    parser.add_argument('--only-device', action='append', metavar='NAME', help='只准這些裝置連線（MagicDNS 名稱或 tailnet IP），可重複；預設不限定')
    parser.add_argument('--dir', action='append', metavar='PATH', help='新 session 可選的起始目錄（家目錄以外），可重複')
    parser.add_argument('--start-url', action='append', metavar='URL', help='瀏覽器第一次啟動時開的網頁，可重複')
    parser.add_argument('--allow-private', action='append', metavar='HOST:PORT', help='瀏覽器可以連的內部網址，可重複；預設只能連公開網站')
    parser.add_argument('--lang', help='瀏覽器的語言（預設 zh-TW）')
    parser.add_argument('--idle-seconds', type=int, help='沒人使用多久後關閉瀏覽器（預設 300 秒）')
    parser.add_argument('--agent-start-if', metavar='COMMAND', help='agent 要啟動瀏覽器前先執行的指令，成功（結束碼 0）才准啟動；預設不限制')
    parser.add_argument('--pi-confirm', choices=['on', 'off'], help='pi 在瀏覽器送出、刪除等動作前是否先問您（預設 on）；在 pi 裡用 /browser-confirm 隨時切換')
    parser.add_argument('--show-port', type=int, metavar='PORT', help='pi 展示圖片、影片、設計的本機埠（預設 9453），0 是關閉')
    parser.add_argument('--rebuild', action='store_true', help='重建容器映像，取得新版 Chrome')
    parser.add_argument('--purge', action='store_true', help='uninstall 時一併刪除登入資料、截圖和上傳的圖片')
    parser.add_argument('--name', default='agent-browser-terminal', help='服務名稱；同機安裝第二份時使用')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', args.name):
        parser.error('--name 只能使用小寫英文字母、數字與連字號')
    try:
        {'install': install, 'pi': install_pi, 'status': status, 'uninstall': uninstall}[args.command](args)
    except InstallError as error:
        sys.exit('錯誤：%s' % error)


if __name__ == '__main__':
    main()
