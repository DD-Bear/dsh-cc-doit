#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""CC_Doit for macOS. Requires Python 3.9+ and standard macOS commands."""

import argparse
import fcntl
import json
import mmap
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import time
import tempfile
from datetime import datetime
from urllib.parse import urlsplit

HOME = Path.home()
STATE = Path(os.environ.get("CC_DOIT_STATE") or HOME / "Library/Application Support/CC_Doit").expanduser().resolve()
CONFIG = STATE / "config.json"
LABEL = "io.github.dd-bear.cc-doit"
AGENT = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
BROWSERS = {
    "chrome": ("Google/Chrome", "Google Chrome"),
    "edge": ("Microsoft Edge", "Microsoft Edge"),
}
POLICY = "disable_non_proxied_udp"


def run(*args, timeout=20):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            if path.exists():
                os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            stream.write(content)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_json(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return value


def write_json(path, data):
    write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def proxy_url(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme in ("http", "https") and parsed.hostname and parsed.port != 0
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
                and not any(character.isspace() for character in value)):
            return value
    except ValueError:
        pass
    raise ValueError("proxy must be an http:// or https:// URL")


def system_proxy(settings):
    values = dict(re.findall(r"^  (\w+) : (.+)$", settings, re.MULTILINE))
    for protocol in ("HTTPS", "HTTP"):
        if values.get(protocol + "Enable") == "1":
            host = values.get(protocol + "Proxy")
            port = values.get(protocol + "Port", "")
            if host and port.isdecimal():
                if ":" in host and not host.startswith("["):
                    host = f"[{host}]"
                return f"http://{host}:{port}"
    return ""


def settings():
    config = read_json(CONFIG) if CONFIG.is_file() else {}
    country = (os.environ.get("CC_DOIT_EXPECT_COUNTRY") or config.get("expect_country") or "").upper()
    if country and not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("expected country must be a two-letter code")
    candidates = (("CC_DOIT_PROXY", os.environ.get("CC_DOIT_PROXY")), ("config.json", config.get("proxy")))
    for source, value in candidates:
        if value:
            return proxy_url(value), source, country
    active = system_proxy(run("/usr/sbin/scutil", "--proxy").stdout)
    if active:
        return proxy_url(active), "system HTTP(S) proxy", country
    for name in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY"):
        value = os.environ.get(name)
        if value:
            return proxy_url(value), name, country
    return "", "", country


def safe_proxy(value):
    if not value:
        return ""
    url = urlsplit(value)
    return f"{url.scheme}://{url.netloc.rsplit('@', 1)[-1]}"


def probe(proxy):
    options = ("-q", "--silent", "--max-time", "12", "--noproxy", "", "--proxy", proxy)
    api = run("/usr/bin/curl", *options, "-o", os.devnull, "-w", "%{http_code}",
              "https://api.anthropic.com/v1/models")
    trace = run("/usr/bin/curl", *options, "https://www.cloudflare.com/cdn-cgi/trace")
    fields = dict(line.split("=", 1) for line in trace.stdout.splitlines() if "=" in line)
    return api.stdout if api.returncode == 0 else "", fields.get("ip", ""), fields.get("loc", "")


def claude_binary():
    return shutil.which("claude") or shutil.which("claude", path=str(HOME / ".local/bin"))


def auth_status():
    executable = claude_binary()
    if not executable:
        return "missing"
    try:
        result = run(executable, "auth", "status")
        logged_in = json.loads(result.stdout).get("loggedIn")
        if logged_in is True:
            return "logged-in"
        if logged_in is False:
            return "logged-out"
    except (ValueError, AttributeError, subprocess.TimeoutExpired):
        pass
    return "unknown"


def desktop_bundle():
    override = os.environ.get("CC_DOIT_DESKTOP_APP")
    candidates = [Path(override).expanduser()] if override else [
        HOME / "Applications/Claude.app", Path("/Applications/Claude.app")]
    if not override and not any(p.is_dir() for p in candidates):
        matches = run("/usr/bin/mdfind", "kMDItemCFBundleIdentifier == 'com.anthropic.claudefordesktop'")
        candidates.extend(Path(line) for line in matches.stdout.splitlines())
    for candidate in candidates:
        info = candidate / "Contents/Info.plist"
        if info.is_file() and plistlib.loads(info.read_bytes()).get("CFBundleIdentifier") == "com.anthropic.claudefordesktop":
            return candidate.resolve()
    if override:
        raise ValueError("CC_DOIT_DESKTOP_APP must point to a Claude Desktop app bundle")
    return None


def desktop():
    bundle = desktop_bundle()
    if not bundle:
        return None
    contents = bundle / "Contents"
    with (contents / "Info.plist").open("rb") as stream:
        version = plistlib.load(stream).get("CFBundleShortVersionString")
    archive = contents / "Resources/app.asar"
    hits = None
    if archive.is_file() and archive.stat().st_size:
        with archive.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            hits = [key for key in ("RTCPeerConnection", "getUserMedia", "iceServers", "stun:")
                    if data.find(key.encode()) >= 0]
    return {"version": version, "webrtc_keywords": hits}


def profile_path(browser, profile):
    directory, _ = BROWSERS[browser]
    if Path(profile).name != profile or profile in ("", ".", ".."):
        raise ValueError("profile must be a directory name such as Default or Profile 1")
    return HOME / "Library/Application Support" / directory / profile / "Preferences"


def browser_policy(browser, profile, action):
    path = profile_path(browser, profile)
    backup = STATE / f"{browser}-{profile}-webrtc.json"
    if action == "status":
        if not path.is_file():
            return "profile-missing"
        return read_webrtc(read_json(path)).get("ip_handling_policy") or "not-set"
    if action == "rollback" and not backup.is_file():
        return "no-saved-change"
    if path.is_symlink():
        raise ValueError(f"refusing to replace a symlink: {path}")
    if run("/usr/bin/pgrep", "-x", BROWSERS[browser][1]).returncode != 1:
        raise ValueError("quit the selected browser before changing its preferences")
    with (path.parent / ".cc-doit-webrtc.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return change_browser_policy(path, backup, action)


def read_webrtc(prefs):
    webrtc = prefs.get("webrtc", {})
    if not isinstance(webrtc, dict):
        raise ValueError("existing webrtc preference must be a JSON object")
    return webrtc


def change_browser_policy(path, backup, action):
    prefs = read_json(path)
    webrtc = read_webrtc(prefs)
    current = webrtc.get("ip_handling_policy")
    saved = {"had_webrtc": "webrtc" in prefs, "had_policy": "ip_handling_policy" in webrtc, "value": current}
    previous = read_json(backup) if backup.is_file() else None
    if previous is not None and current != POLICY:
        if any(saved[key] != previous[key] for key in ("had_policy", "value")):
            raise ValueError("the WebRTC value changed since apply; saved value kept for review")
    if action == "apply":
        if current == POLICY:
            return "already-applied"
        if previous is None:
            write_json(backup, saved)
        prefs.setdefault("webrtc", {})["ip_handling_policy"] = POLICY
    else:
        if previous is None:
            return "no-saved-change"
        if current != POLICY:
            backup.unlink()
            return "already-restored"
        if previous["had_policy"]:
            webrtc["ip_handling_policy"] = previous["value"]
        else:
            webrtc.pop("ip_handling_policy", None)
        if not previous["had_webrtc"] and not webrtc:
            prefs.pop("webrtc", None)
    write_json(path, prefs)
    if action == "rollback":
        backup.unlink()
    return "applied" if action == "apply" else "rolled-back"


def snapshot(network, verify):
    proxy, source, expected = settings()
    code, ip, country = probe(proxy) if network and proxy else ("", "", "")
    browsers = {}
    for browser in BROWSERS:
        root = profile_path(browser, "Default").parent.parent
        profiles = {"Default"}
        try:
            if root.is_dir():
                profiles.update(p.name for p in root.iterdir() if (p / "Preferences").is_file())
        except OSError:
            browsers[browser + "/profiles"] = "unreadable"
        for profile in sorted(profiles):
            key = browser if profile == "Default" else f"{browser}/{profile}"
            try:
                browsers[key] = browser_policy(browser, profile, "status")
            except (OSError, ValueError):
                browsers[key] = "unreadable"
    auth = auth_status()
    data = {"timestamp": datetime.now().astimezone().isoformat(), "proxy": safe_proxy(proxy), "proxy_source": source,
            "network_probed": bool(network and proxy), "anthropic_http": code, "probe_ip": ip, "probe_country": country,
            "expected_country": expected, "browser_preferences": browsers, "claude_code_auth": auth,
            "claude_desktop": desktop()}
    if not verify:
        data["dns_servers"] = sorted(set(re.findall(r"nameserver\[\d+\]\s*:\s*(\S+)",
                                                   run("/usr/sbin/scutil", "--dns").stdout)))
        data["ipv6_addresses"] = [address for address in re.findall(r"^\s*inet6\s+([^\s%]+)",
                                 run("/sbin/ifconfig", "-a").stdout, re.MULTILINE)
                                   if address != "::1" and not address.lower().startswith("fe80:")]
        write_json(STATE / "baseline-latest.json", data)
        return data
    failures = []
    warnings = []
    try:
        data["routing"] = routing("status")
    except (ValueError, OSError):
        data["routing"] = {"configured": False}
    if not data["routing"]["configured"]:
        warnings.append("Claude domain routing unverified for the current proxy")
    elif data["routing"].get("runtime") != "active":
        warnings.append("Claude rules missing or unverified in running Mihomo")
    elif data["routing"].get("outbound") != "proxy":
        warnings.append("Mihomo selected outbound: " + data["routing"].get("outbound", "unknown"))
    previous_report = STATE / "verify-latest.json"
    if previous_report.is_file() and data["claude_desktop"]:
        old = read_json(previous_report).get("claude_desktop") or {}
        if old.get("version") and old["version"] != data["claude_desktop"]["version"]:
            warnings.append("Claude Desktop version changed; repeat the UDP sample")
    try:
        data["desktop_udp_filter"] = firewall("status")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        data["desktop_udp_filter"] = "unknown"
    if data["claude_desktop"] and data["desktop_udp_filter"] != "enabled":
        warnings.append("desktop UDP filter is not enabled")
    if network and proxy:
        data["domestic_probe"] = direct_check(proxy)
        if data["domestic_probe"] != "same-exit":
            warnings.append("domestic direct/proxy exit comparison inconclusive or different")
    if not proxy:
        failures.append("HTTP(S) proxy not detected")
    elif not network:
        warnings.append("network probes skipped; use --network to run them")
    elif code != "401":
        failures.append("explicit proxy probe did not receive the expected unauthenticated Anthropic 401")
    if network and proxy and expected and country != expected:
        (failures if country else warnings).append("expected country did not match the Cloudflare probe")
    if auth != "logged-in":
        warnings.append("Claude Code login could not be confirmed")
    for browser, policy in browsers.items():
        if policy not in (POLICY, "profile-missing"):
            warnings.append(f"{browser} has no matching WebRTC preference")
    data.update(overall="FAIL" if failures else "WARN" if warnings else "PASS",
                failures=failures, warnings=warnings)
    write_json(STATE / "verify-latest.json", data)
    return data


def schedule(action, network):
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    if run("/bin/launchctl", "print", domain).returncode:
        raise ValueError("weekly checks require a logged-in macOS GUI session")
    loaded = run("/bin/launchctl", "print", target).returncode == 0
    if action == "status":
        return "loaded" if loaded else "configured-not-loaded" if AGENT.exists() else "missing"
    if loaded and not AGENT.is_file():
        raise ValueError("weekly check is loaded using a different plist")
    if AGENT.exists():
        existing = plistlib.loads(AGENT.read_bytes())
        arguments = existing.get("ProgramArguments", [])
        if (existing.get("Label") != LABEL or len(arguments) < 3
                or Path(arguments[1]).resolve() != Path(__file__).resolve() or arguments[2] != "verify"):
            raise ValueError("weekly check belongs to another installation; use its original entry point")
    if action == "remove":
        if loaded and run("/bin/launchctl", "bootout", target).returncode:
            raise ValueError("launchctl bootout failed; plist retained")
        AGENT.unlink(missing_ok=True)
        return "removed"
    arguments = [sys.executable, str(Path(__file__).resolve()), "verify"]
    if network:
        arguments.append("--network")
    locations = {name: str(Path(os.environ[name]).expanduser().resolve()) for name in
                 ("CC_DOIT_VERGE_DIR", "CC_DOIT_MIHOMO_CONFIG", "CC_DOIT_MIHOMO_SOCKET", "CC_DOIT_DESKTOP_APP")
                 if os.environ.get(name)}
    proxy, source, country = settings()
    if proxy and source not in ("system HTTP(S) proxy", "config.json"):
        if urlsplit(proxy).username is not None:
            raise ValueError("weekly checks cannot store proxy credentials; configure a system proxy first")
        locations["CC_DOIT_PROXY"] = proxy
    if os.environ.get("CC_DOIT_EXPECT_COUNTRY"):
        locations["CC_DOIT_EXPECT_COUNTRY"] = country
    plist = plistlib.dumps({
        "Label": LABEL, "ProgramArguments": arguments,
        "EnvironmentVariables": {**locations, "CC_DOIT_STATE": str(STATE), "PATH": os.environ.get("PATH", os.defpath)},
        "StartCalendarInterval": {"Weekday": 1, "Hour": 10, "Minute": 0},
    })
    created = not AGENT.exists()
    if created:
        write(AGENT, plist)
    elif AGENT.read_bytes() != plist:
        raise ValueError("weekly check already configured differently; remove it before reinstalling")
    if not loaded:
        result = run("/bin/launchctl", "bootstrap", domain, str(AGENT))
        if result.returncode:
            if created:
                AGENT.unlink()
            raise ValueError(f"launchctl bootstrap failed: {result.stderr.strip()}")
    return "loaded"


def selected_outbound(proxies, group):
    visited = set()
    name = group
    while name and name not in visited:
        visited.add(name)
        node = proxies.get(name, {})
        kind = str(node.get("type", "")).lower()
        if kind == "direct" or name == "DIRECT":
            return "direct"
        if kind in ("reject", "rejectdrop", "pass", "loadbalance", "relay") or not kind:
            return "unknown"
        if "all" not in node and "now" not in node:
            # Only known transport types establish a proxied outbound.
            return "proxy" if kind in ("shadowsocks", "shadowsocksr", "socks5", "http", "vmess",
                                        "vless", "trojan", "hysteria", "hysteria2", "tuic",
                                        "wireguard", "ssh", "snell", "mieru", "anytls") else "unknown"
        name = node.get("now")
    return "unknown"


def routing(action, group=""):
    root = Path(os.environ.get("CC_DOIT_VERGE_DIR") or HOME / "Library/Application Support/io.github.clash-verge-rev.clash-verge-rev").expanduser()
    config = os.environ.get("CC_DOIT_MIHOMO_CONFIG", "")
    if config:
        config = str(Path(config).expanduser().resolve())
    if action == "status" and not config and not (root / "profiles.yaml").exists():
        return {"backend": "unmanaged", "configured": None, "runtime": "unknown"}
    helper = Path(__file__).with_name("verge.rb")
    proc = run("/usr/bin/ruby", str(helper), action, str(root), str(STATE), group, config)
    if proc.returncode:
        raise ValueError("Proxy rules unavailable or conflicting; check the active profile, group and saved changes")
    result = json.loads(proc.stdout)
    result["backend"] = "mihomo" if config else "verge"
    if action == "status":
        rules = result.pop("rules") or []
        declared = result.pop("controller_socket", None)
        override = os.environ.get("CC_DOIT_MIHOMO_SOCKET")
        candidates = [Path(declared).expanduser()] if declared else []
        if not config:
            candidates.extend([Path(f"/var/run/clash-verge-service/users/{os.getuid()}/verge-mihomo.sock"),
                               Path(tempfile.gettempdir()) / "verge-mihomo.sock"])
        if override:
            candidates = [Path(override).expanduser()]
        socket = next((p for p in candidates if p.is_absolute() and p.is_socket()), None)
        result["runtime"] = "unknown"
        if socket is not None:
            def query(endpoint):
                response = run("/usr/bin/curl", "-qfsS", "--max-time", "3", "--noproxy", "*",
                               "--unix-socket", str(socket), "http://localhost/" + endpoint)
                return json.loads(response.stdout) if response.returncode == 0 else {}
            active = query("rules").get("rules")
            config = query("configs")
            mode = config.get("mode")
            result["tun_enabled"] = config.get("tun", {}).get("enable")
            if active is not None and mode:
                head = [f"DOMAIN-SUFFIX,{r.get('payload')},{r.get('proxy')}" for r in active[:4]
                        if r.get("type") == "DomainSuffix"]
                result["runtime"] = "active" if mode == "rule" and rules and rules == head else "not-active"
                if result["runtime"] == "active":
                    group = active[0]["proxy"]
                    result["outbound"] = selected_outbound(query("proxies").get("proxies", {}), group)
    return result


def firewall(action):
    host = Path("/Applications/CCDoitFirewall.app/Contents/MacOS/host")
    if not host.is_file():
        if action == "apply":
            raise ValueError("install the signed CCDoitFirewall.app in /Applications first")
        return "not-installed"
    if action == "apply":
        completed = subprocess.run([str(host), action])
    else:
        completed = run(str(host), action)
    if completed.returncode:
        raise ValueError("system extension operation failed")
    return completed.stdout.strip() if action == "status" else action + "-completed"


def sample_udp(seconds):
    if not 1 <= seconds <= 300:
        raise ValueError("sample duration must be 1–300 seconds")
    deadline = time.monotonic() + seconds
    observed = set()
    processes = set()
    bundle = desktop_bundle()
    while bundle:
        listing = run("/bin/ps", "-axo", "pid=,comm=")
        if listing.returncode:
            raise ValueError("cannot enumerate processes")
        pids = [pid for pid, executable in re.findall(r"^\s*(\d+)\s+(/.+)$", listing.stdout, re.MULTILINE)
                if executable.startswith(str(bundle / "Contents") + "/")]
        processes.update(pids)
        if pids:
            sockets = run("/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(pids), "-iUDP", "-Fn")
            if sockets.returncode not in (0, 1) or sockets.stderr.strip():
                raise ValueError("UDP socket inspection incomplete")
            observed.update(line[1:] for line in sockets.stdout.splitlines() if line.startswith("n"))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(1, remaining))
    return {"seconds": seconds, "pids": sorted(processes), "udp_endpoints": sorted(observed),
            "status": "sampled" if processes else "desktop-not-running"}


def direct_check(proxy):
    results = []
    for options in (("--noproxy", "*"), ("--noproxy", "", "--proxy", proxy)):
        response = run("/usr/bin/curl", "-q", "-fsS", "--max-time", "10", *options, "https://myip.ipip.net/")
        match = re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", response.stdout)
        results.append(match.group() if response.returncode == 0 and match else None)
    return "unavailable" if not all(results) else "same-exit" if results[0] == results[1] else "different-exit"


def rollback_all():
    operations = [("firewall", lambda: firewall("rollback")), ("schedule", lambda: schedule("remove", False)), ("routing", lambda: routing("rollback"))]
    for backup in sorted(STATE.glob("*-webrtc.json")):
        browser, _, profile = backup.name[:-len("-webrtc.json")].partition("-")
        if browser in BROWSERS:
            operations.append((backup.stem, lambda b=browser, p=profile: browser_policy(b, p, "rollback")))
    results = {}
    failures = []
    for name, operation in operations:
        try:
            results[name] = operation()
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            failures.append(name)
            results[name] = str(error)
    return {"overall": "FAIL" if failures else "PASS", "operations": results}


def install(force):
    source = Path(__file__).resolve().parents[1]
    target = HOME / ".dsh/skills/cc-doit"
    if source == target.resolve():
        return str(target)
    if target.exists() and not force:
        raise ValueError("skill already installed; use install --force to update")
    for name in ("SKILL.md", "README.md", "LICENSE", "macos/cc-doit.py", "macos/verge.rb"):
        destination = target / name
        write(destination, (source / name).read_bytes())
    return str(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup")
    setup.add_argument("action", choices=("detect", "save", "show", "clear"))
    for name in ("baseline", "verify"):
        commands.add_parser(name).add_argument("--network", action="store_true")
    browser = commands.add_parser("webrtc")
    browser.add_argument("action", choices=("status", "apply", "rollback"))
    browser.add_argument("browser", choices=BROWSERS)
    browser.add_argument("--profile", default="Default")
    route = commands.add_parser("route")
    route.add_argument("args", nargs=argparse.REMAINDER)
    commands.add_parser("desktop").add_argument("--sample", type=int, metavar="SECONDS")
    rules = commands.add_parser("routing")
    rules.add_argument("action", choices=("apply", "status", "rollback"))
    rules.add_argument("--group", default="")
    commands.add_parser("firewall").add_argument("action", choices=("apply", "status", "rollback"))
    commands.add_parser("rollback")
    job = commands.add_parser("schedule")
    job.add_argument("action", choices=("status", "install", "remove"))
    job.add_argument("--network", action="store_true", help="run network probes in scheduled checks")
    commands.add_parser("install").add_argument("--force", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("this entry point requires macOS")
    try:
        if args.command == "setup":
            if args.action == "clear":
                CONFIG.unlink(missing_ok=True)
                result = {"cleared": True}
            elif args.action == "show":
                config = read_json(CONFIG) if CONFIG.is_file() else {}
                result = {"proxy": safe_proxy(config.get("proxy", "")), "expect_country": config.get("expect_country", "")}
            else:
                proxy, source, country = settings()
                if args.action == "save":
                    if urlsplit(proxy).username is not None:
                        raise ValueError("keep proxy credentials in the environment; they are never saved")
                    write_json(CONFIG, {"proxy": "" if source == "system HTTP(S) proxy" else proxy,
                                        "expect_country": country})
                result = {"proxy": safe_proxy(proxy), "source": source, "expect_country": country}
        elif args.command in ("baseline", "verify"):
            result = snapshot(args.network, args.command == "verify")
        elif args.command == "webrtc":
            result = {"status": browser_policy(args.browser, args.profile, args.action)}
        elif args.command == "desktop":
            result = {"claude_desktop": desktop()}
            if args.sample is not None:
                result["udp"] = sample_udp(args.sample)
        elif args.command == "firewall":
            result = {"status": firewall(args.action)}
        elif args.command == "routing":
            result = routing(args.action, args.group)
        elif args.command == "rollback":
            result = rollback_all()
        elif args.command == "schedule":
            result = {"status": schedule(args.action, args.network)}
        elif args.command == "install":
            result = {"installed": install(args.force)}
        elif args.command == "route":
            executable = claude_binary()
            proxy, _, _ = settings()
            if not executable or not proxy:
                raise ValueError("route requires Claude Code and an HTTP(S) proxy")
            env = dict(os.environ, HTTP_PROXY=proxy, HTTPS_PROXY=proxy, http_proxy=proxy, https_proxy=proxy,
                       NO_PROXY="", no_proxy="")
            arguments = args.args[1:] if args.args[:1] == ["--"] else args.args
            os.execve(executable, [executable, *arguments], env)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get("overall") == "FAIL")
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException, subprocess.TimeoutExpired) as error:
        print(f"CC_Doit: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
