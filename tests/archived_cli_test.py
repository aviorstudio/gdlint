"""Exercise the actual archived CLI using disposable project directories."""
import hashlib
import os
from pathlib import Path
import platform
import stat
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile


def archived_binary(destination):
    system = os.environ.get('AKROS_RUST_PLATFORM') or platform.system()
    detected_architecture = {
        'amd64': 'x86_64', 'x86_64': 'x86_64',
        'aarch64': 'arm64', 'arm64': 'arm64',
    }.get(platform.machine().lower())
    architecture = os.environ.get('AKROS_RUST_ARCH') or detected_architecture
    windows = system == 'Windows'
    executable = 'gdlint.exe' if windows else 'gdlint'
    extension = 'zip' if windows else 'tar.gz'
    archive = Path('dist') / f'gdlint_{system}_{architecture}.{extension}'
    checksums = {
        filename: digest
        for digest, filename in (
            line.split() for line in Path('dist/checksums.txt').read_text().splitlines()
        )
    }
    with archive.open('rb') as source:
        assert hashlib.file_digest(source, 'sha256').hexdigest() == checksums[archive.name]

    expected = {
        executable: Path(os.environ['GDLINT_TEST_BINARY']).read_bytes(),
        'README.md': Path('README.md').read_bytes(),
    }
    destination.mkdir()
    binary = destination / executable
    if windows:
        with zipfile.ZipFile(archive) as package:
            assert sorted(package.namelist()) == sorted(expected)
            for name, contents in expected.items():
                entry = package.getinfo(name)
                kind = stat.S_IFMT(entry.external_attr >> 16)
                assert not entry.is_dir() and kind in (0, stat.S_IFREG)
                assert entry.file_size == len(contents)
                archived = package.read(entry)
                assert archived == contents
                if name == executable:
                    binary.write_bytes(archived)
    else:
        with tarfile.open(archive, 'r:gz') as package:
            assert sorted(package.getnames()) == sorted(expected)
            for name, contents in expected.items():
                entry = package.getmember(name)
                assert entry.isfile() and entry.size == len(contents)
                with package.extractfile(entry) as source:
                    archived = source.read()
                assert archived == contents
                if name == executable:
                    binary.write_bytes(archived)

    binary.chmod(0o755)
    return binary


def run(binary, root, args, success=True, message=None):
    result = subprocess.run([binary, *args], cwd=root, text=True, capture_output=True, timeout=20)
    if (result.returncode == 0) != success:
        raise AssertionError(result.stdout+result.stderr)
    if message and message not in result.stdout+result.stderr:
        raise AssertionError('expected diagnostic missing: '+message)


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    binary = archived_binary(root / 'binary')
    project = root / 'project'
    project.mkdir()
    run(binary, project, ['version'], message='gdlint ')
    run(binary, project, ['unknown'], False, 'unknown command')
    run(binary, project, ['init', 'version'], False, 'expected at most one command')
    run(binary, project, [], False, 'project.godot')
    marker = project / 'project.godot'
    marker.mkdir()
    run(binary, project, [], False, 'expected a file')
    marker.rmdir()
    marker.write_text('[application]\nconfig/name="Disposable CLI fixture"\n')
    run(binary, project, ['init'], message='Created default configuration')
    config = project / 'gdlint.toml'
    original = config.read_bytes()
    assert isinstance(tomllib.loads(original.decode()), dict) and tomllib.loads(original.decode())
    run(binary, project, ['init'], False, 'config already exists')
    assert config.read_bytes() == original
    run(binary, project, [])
    config.write_text('{malformed')
    run(binary, project, [], False, 'invalid config file')
print('Nine archived CLI checks passed, including restored success and config preservation')
