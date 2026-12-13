"""Build and stage the complete UNO Q runtime without operator state or raw images."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'build/stabilize'
IMAGE = 'unoq_sketch.ino.elf-zsk.bin'
FLAGS = 'compiler.cpp.extra_flags=-DEXO_SPI3=2 -DEXO_SPI_BLOCK=960'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def firmware(directory, options):
    if (options['fqbn'] != 'arduino:zephyr:unoq' or options['customBuildProperties'] != FLAGS
            or '/zephyr/1.1.0' not in options['hardwareFolders']):
        raise ValueError('Unexpected core or graphics build')
    path = directory / IMAGE
    data = path.read_bytes()
    if (path.is_symlink() or not 100000 < len(data) <= 786432 or data[:7] != b'\x7fELF\x01\x01\x01'
            or struct.unpack_from('<I', data, 8)[0] != len(data)
            or data[18:20] != b'\x28\x00' or b'sx_spi3\0' not in data or b'"parts":2' not in data):
        raise ValueError('Invalid UNO Q packaged graphics sketch')
    return path


def runtime():
    yield from ROOT.glob('*.py')
    for folder in ('exo_render', 'mission_control', 'unoq_sketch'):
        for p in (ROOT/folder).rglob('*'):
            if p.is_file() and not p.name.startswith('.') and p.suffix not in ('.pyc', '.so', '.o'):
                yield p
    yield from (ROOT/'wokwi').glob('*.py')


def manifest(path, files):
    path.write_text(''.join(f'{digest(f)}  {f.relative_to(path.parent)}\n' for f in sorted(files)))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cache = OUT/'cache'
    subprocess.run(['arduino-cli','compile','--fqbn','arduino:zephyr:unoq','--build-property',FLAGS,
                    '--build-path',cache,'--output-dir',OUT/'graphics',ROOT/'unoq_sketch'], check=True)
    metadata = cache/'build.options.json'
    image = firmware(OUT/'graphics', json.loads(metadata.read_text()))
    if digest(image) != digest(cache/IMAGE):
        raise ValueError('Output differs from build cache')
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        stage = Path(tmp)
        files = stage/'files'
        for source in runtime():
            dest = files/source.relative_to(ROOT)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source, dest)
        manifest(files/'HOST.sha256', (f for f in files.rglob('*') if f.is_file()))
        # Existing assets are hash checked in place. Never replace mission/operator data.
        assets = [f for f in (ROOT/'data').rglob('*') if f.is_file() and not f.name.startswith('.')]
        (stage/'ASSETS.sha256').write_text(''.join(f'{digest(f)}  {f.relative_to(ROOT)}\n' for f in sorted(assets)))
        for source in (image,metadata,Path(__file__).with_name('spi16_app_only.cfg'),
                       Path(__file__).with_name('activate_stable.sh'),Path(__file__).with_name('verify_stable.py')):
            shutil.copy2(source,stage/source.name)
        manifest(stage/'SHA256SUMS', (f for f in stage.rglob('*') if f.is_file()))
        release = OUT/('stable-'+digest(stage/'SHA256SUMS')[:12])
        if release.exists():
            subprocess.run(['shasum','-a','256','-c','SHA256SUMS'],cwd=release,check=True,stdout=subprocess.DEVNULL)
        else:
            shutil.copytree(stage,release)
        print(release, digest(image))


if __name__ == '__main__':
    main()
