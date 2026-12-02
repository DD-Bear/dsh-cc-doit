# SPDX-License-Identifier: MIT
"""Build a local app; optionally sign using matching Developer ID provisioning profiles."""
import argparse
from pathlib import Path
import plistlib
import shutil
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--identity")
parser.add_argument("--team")
parser.add_argument("--host-profile", type=Path)
parser.add_argument("--filter-profile", type=Path)
args = parser.parse_args()
signing = [args.identity, args.team, args.host_profile, args.filter_profile]
if any(signing) and not all(signing):
    parser.error("signing requires identity, team and both profiles")
root = Path(__file__).resolve().parent
host_id = "io.github.dd-bear.cc-doit.firewall"
provider_id = host_id + ".filter"
app = args.output.resolve() / "CCDoitFirewall.app"
app.mkdir(parents=True, exist_ok=False)
extension = app / "Contents/Library/SystemExtensions" / (provider_id + ".systemextension")
for bundle, identifier, source, profile in ((extension, provider_id, "provider", args.filter_profile),
                                            (app, host_id, "host", args.host_profile)):
    contents = bundle / "Contents"
    binary = contents / "MacOS" / source
    binary.parent.mkdir(parents=True)
    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-fblocks", "-mmacosx-version-min=11.0",
                    str(root / (source + ".m")), "-framework", "Foundation", "-framework", "Security",
                    "-framework", "NetworkExtension", "-framework", "SystemExtensions", "-o", str(binary)], check=True)
    info = dict(CFBundleExecutable=source, CFBundleIdentifier=identifier, CFBundleVersion="1",
                CFBundleShortVersionString="1.0", CFBundleName="CCDoitFirewall",
                CFBundlePackageType="SYSX" if source == "provider" else "APPL")
    if source == "provider":
        info["NetworkExtension"] = {"NEMachServiceName": (args.team or "UNSIGNED") + "." + provider_id,
                                    "NEProviderClasses": {"com.apple.networkextension.filter-data": "ClaudeUDPFilter"}}
    else:
        info["NSSystemExtensionUsageDescription"] = "Block outbound UDP for Claude Desktop and its signed helpers."
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    if all(signing):
        shutil.copyfile(profile, contents / "embedded.provisionprofile")
        entitlements = {"com.apple.application-identifier": args.team + "." + identifier,
                        "com.apple.developer.team-identifier": args.team,
                        "com.apple.developer.networking.networkextension": ["content-filter-provider-systemextension"]}
        if source == "host":
            entitlements["com.apple.developer.system-extension.install"] = True
        ent_file = args.output / (source + ".entitlements")
        ent_file.write_bytes(plistlib.dumps(entitlements))
        subprocess.run(["codesign", "--force", "--timestamp", "--options", "runtime", "--entitlements",
                        str(ent_file), "--sign", args.identity, str(bundle)], check=True)
print(app)
