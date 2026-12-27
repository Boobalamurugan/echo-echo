"""Stage a real binary .deb. No maintainer scripts and no changes to user homes."""
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_assistant import __version__

# Packaging-only revision; the bundled application version is unchanged.
DEBIAN_VERSION = f'{__version__}-15'
BASELINE_GLIBC = (2, 35)


def check_glibc_baseline(bundle: Path) -> None:
    """Reject a stale/newer frozen bundle before assigning 22.04 dependencies."""
    count = 0
    for path in bundle.rglob('*'):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open('rb') as stream:
            if stream.read(4) != b'\x7fELF':
                continue
        count += 1
        result = subprocess.run(['readelf', '--version-info', str(path)], text=True,
                                capture_output=True, check=True)
        for major, minor in re.findall(r'\bGLIBC_(\d+)\.(\d+)\b', result.stdout):
            if (int(major), int(minor)) > BASELINE_GLIBC:
                raise SystemExit(f'{path} requires GLIBC_{major}.{minor}; Ubuntu 22.04 has GLIBC_2.35.')
    if not count:
        raise SystemExit(f'No ELF binaries found in {bundle}.')


def build(bundle: Path, output: Path):
    if subprocess.check_output(['dpkg', '--print-architecture'], text=True).strip() != 'amd64':
        raise SystemExit('This package definition requires native amd64.')
    os_release = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line)
    if os_release.get('ID', '').strip('"') != 'ubuntu' or os_release.get('VERSION_ID', '').strip('"') != '22.04':
        raise SystemExit('Package only a bundle built on Ubuntu 22.04 amd64; do not relabel newer binaries.')
    if not (bundle / 'echo-echo').is_file():
        raise SystemExit('Build the standalone executable first.')
    check_glibc_baseline(bundle)
    stage = ROOT / 'build' / 'deb-stage'
    if stage.exists():
        shutil.rmtree(stage)
    install = stage / 'opt' / 'echo-echo'
    shutil.copytree(bundle, install, symlinks=True)
    binary_dir = stage / 'usr' / 'bin'
    binary_dir.mkdir(parents=True)
    shutil.copy2(ROOT / 'packaging/linux/echo-echo-launcher', binary_dir / 'echo-echo')
    (binary_dir / 'echo-echo').chmod(0o755)
    applications = stage / 'usr/share/applications'
    applications.mkdir(parents=True)
    shutil.copy2(ROOT / 'packaging/linux/io.github.navee.echo.desktop', applications)
    icons = stage / 'usr/share/icons/hicolor/scalable/apps'
    icons.mkdir(parents=True)
    shutil.copy2(ROOT / 'voice_assistant/assets/icons/download.svg', icons / 'echo-echo.svg')
    documentation = stage / 'usr/share/doc/echo-echo'
    documentation.mkdir(parents=True)
    shutil.copy2(ROOT / 'README.md', documentation / 'README.md')
    shutil.copy2(ROOT / 'LICENSE', documentation / 'copyright')
    shutil.copy2(ROOT / 'NOTICE.md', documentation / 'NOTICE.md')
    shutil.copy2(ROOT / 'build/cpu-assets/LICENSE-cactus.txt', documentation / 'LICENSE-cactus.txt')
    # Preserve available upstream license files, including licenses in dist-info.
    inventory = []
    excluded = {'pyinstaller', 'pyinstaller-hooks-contrib', 'altgraph', 'triton'}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata['Name']
        if name.lower() in excluded:
            continue
        inventory.append(f'{name}=={distribution.version}')
        for file in distribution.files or []:
            if any(token in file.name.lower() for token in ('license', 'copying')):
                source = Path(distribution.locate_file(file))
                if source.is_file():
                    target = documentation / 'third-party' / name / str(file).replace('..', '_')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
    (documentation / 'DEPENDENCIES.txt').write_text('\n'.join(sorted(inventory)) + '\n')
    control = stage / 'DEBIAN'
    control.mkdir()
    size = sum(p.lstat().st_size for p in stage.rglob('*') if not p.is_dir() or p.is_symlink()) // 1024
    # Qt xcb/Wayland, PortAudio and system graphics/text libraries.
    # t64 renamed packages on newer Ubuntu releases provide the same library
    # SONAMEs. Alternatives keep one .deb installable on 22.04, 24.04 and 26.04.
    depends = ('util-linux, libc6 (>= 2.35), libstdc++6, libgcc-s1, libportaudio2, '
        'libasound2 | libasound2t64, libpulse0, libglib2.0-0 | libglib2.0-0t64, libdbus-1-3, libx11-6, libx11-xcb1, '
        'libxcb1, libxcb-shape0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, '
        'libxcb-render-util0, libxcb-xinerama0, libxcb-xkb1, libxkbcommon0, '
        'libxkbcommon-x11-0, libxcomposite1, libxdamage1, libxfixes3, libxrandr2, '
        'libxtst6, libxi6, libdrm2, libgbm1, libgl1, libegl1, libfontconfig1, '
        'libwayland-cursor0, libwayland-egl1, libfreetype6, libcups2 | libcups2t64, libpango-1.0-0, libcairo2')
    (control / 'control').write_text(f'''Package: echo-echo
Version: {DEBIAN_VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: Echo Echo contributors
Installed-Size: {size}
Depends: {depends}
Description: Local voice typing for the Linux desktop (beta)
 Bundled Python and Qt with Whistle CPU weights and native engine included.
 Optional NVIDIA GPU models and runtime download separately through the application.
''')
    # Normalize permission/ownership in archive, irrespective of build umask.
    for path in stage.rglob('*'):
        if path.is_symlink():
            continue
        path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / 'EchoEcho-linux-amd64.deb'
    subprocess.run(['dpkg-deb', '--root-owner-group', '-Zzstd', '-z6', '--build', str(stage), str(artifact)], check=True)
    with artifact.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    (output / 'SHA256SUMS.txt').write_text(f'{digest}  {artifact.name}\n')
    (output / 'RELEASE_NOTES.md').write_text(
        f'# Echo Echo {DEBIAN_VERSION} (beta)\n\n'
        'See README.md in the package for usage and limitations.\n'
    )
    return artifact


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--bundle', type=Path, default=ROOT / 'dist/echo-echo')
    parser.add_argument('--output', type=Path, default=ROOT / f'dist/EchoEcho-v{DEBIAN_VERSION}-ubuntu22.04-baseline-test')
    options = parser.parse_args()
    print(build(options.bundle, options.output))
