from dataclasses import replace
from pathlib import Path
from threading import Event
import hashlib
import io
import json
import os
import stat
import struct
import zipfile
import pytest
from caelab_prep.reconstruction.runtime_install import catalog, install_package, inspect_runtime, native_target


def archive_fixture(tmp_path,*,extra=None,target='linux64'):
    header=bytearray(128)
    if target=='win64':
        header[:2]=b'MZ';header[60:64]=struct.pack('<I',64);header[64:70]=b'PE\0\0\x64\x86'
    else:
        header[:6]=b'\x7fELF\x02\x01';header[18:20]=struct.pack('<H',183 if target=='linuxa64' else 62)
    path=tmp_path/'official-fixture.zip'
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('OpenCourant/hm_cfg_files/test.cfg','own synthetic test')
        z.writestr('OpenCourant/LICENSE','own synthetic test license')
        for role in ['starter','engine']:
            name=f'OpenCourant/exec/{role}_{target}'+('.exe' if target=='win64' else '_gf')
            info=zipfile.ZipInfo(name);info.external_attr=(stat.S_IFREG|0o755)<<16;z.writestr(info,header)
        for name,data in extra or []:z.writestr(name,data)
    package=replace(catalog()[target],sha256=hashlib.sha256(path.read_bytes()).hexdigest(),release='test-1')
    return package,path


@pytest.mark.parametrize('target',['linux64','linuxa64','win64'])
def test_offline_install_retains_all_members_and_selects_without_execution(tmp_path,target):
    package,archive=archive_fixture(tmp_path,target=target)
    result=install_package(package,tmp_path/'solvers',archive=archive)
    assert result['target']==target
    assert Path(result['root'],'LICENSE').read_text()=='own synthetic test license'
    receipt=json.loads(Path(result['installation'],'installation.json').read_text())
    assert len(receipt['files'])==4
    for row in receipt['files']:
        path=Path(result['installation'],row['path'])
        assert path.stat().st_size==row['size']
        assert hashlib.sha256(path.read_bytes()).hexdigest()==row['sha256']
    assert inspect_runtime(result['installation'],target=target)['starter']==result['starter']
    before={p.relative_to(result['installation']):p.read_bytes() for p in Path(result['installation']).rglob('*') if p.is_file()}
    with pytest.raises(FileExistsError):install_package(package,tmp_path/'solvers',archive=archive)
    assert before=={p.relative_to(result['installation']):p.read_bytes() for p in Path(result['installation']).rglob('*') if p.is_file()}


def test_bad_hash_never_publishes_or_modifies_other_installations(tmp_path):
    package,archive=archive_fixture(tmp_path);parent=tmp_path/'solvers';parent.mkdir();(parent/'existing').write_text('untouched')
    with pytest.raises(ValueError,match='SHA-256'):
        install_package(replace(package,sha256='0'*64),parent,archive=archive)
    assert list(parent.iterdir())==[parent/'existing']
    assert (parent/'existing').read_text()=='untouched'


@pytest.mark.parametrize('bad',['../escape','OpenCourant/../../escape','/tmp/escape','OpenCourant/C:escape','OpenCourant/CON.txt','OpenCourant/a\\b','OpenCourant/a.','OpenCourant/LICENSE'])
def test_bad_archive_paths_do_not_publish(tmp_path,bad):
    package,archive=archive_fixture(tmp_path,extra=[(bad,'x')])
    with pytest.raises(ValueError):install_package(package,tmp_path/'solvers',archive=archive)
    assert not list((tmp_path/'solvers').iterdir())


def test_link_archive_is_rejected(tmp_path):
    link=zipfile.ZipInfo('OpenCourant/link');link.external_attr=(stat.S_IFLNK|0o777)<<16
    package,archive=archive_fixture(tmp_path,extra=[(link,'../../elsewhere')])
    with pytest.raises(ValueError,match='link'):install_package(package,tmp_path/'solvers',archive=archive)


@pytest.mark.parametrize('phase',['verify','extract'])
def test_cancellation_rolls_back_only_its_own_staging(tmp_path,phase):
    package,archive=archive_fixture(tmp_path);cancel=Event()
    def progress(current,*_):
        if current==phase:cancel.set()
    with pytest.raises(InterruptedError):install_package(package,tmp_path/'solvers',archive=archive,cancel=cancel,progress=progress)
    assert not list((tmp_path/'solvers').iterdir())


class Response(io.BytesIO):
    def __init__(self,data,length=None,url='https://release-assets.githubusercontent.com/example'):
        super().__init__(data);self.headers={} if length is None else {'Content-Length':str(length)};self.url=url
    def geturl(self):return self.url


def test_streamed_download_unknown_length_and_offline_failure(tmp_path):
    package,archive=archive_fixture(tmp_path);payload=archive.read_bytes();events=[]
    result=install_package(package,tmp_path/'download',opener=lambda *a,**kw:Response(payload),progress=lambda *args:events.append(args))
    assert Path(result['root']).is_dir()
    assert {'download','verify','extract','installed'}=={row[0] for row in events}
    def offline(*_,**__):raise OSError('offline')
    with pytest.raises(OSError,match='offline'):install_package(package,tmp_path/'offline',opener=offline)
    assert not list((tmp_path/'offline').iterdir())


@pytest.mark.parametrize('kind',['short','insecure'])
def test_incomplete_or_downgraded_download_rejected(tmp_path,kind):
    package,archive=archive_fixture(tmp_path);payload=archive.read_bytes()
    def opener(*_,**__):return Response(payload,length=len(payload)+1 if kind=='short' else None,url='http://insecure/' if kind=='insecure' else 'https://safe/')
    with pytest.raises((ValueError,OSError)):install_package(package,tmp_path/'solvers',opener=opener)
    assert not list((tmp_path/'solvers').iterdir())


def test_disk_preflight_preserves_everything(tmp_path,monkeypatch):
    import caelab_prep.reconstruction.runtime_install as runtime
    from types import SimpleNamespace
    package,archive=archive_fixture(tmp_path)
    monkeypatch.setattr(runtime.shutil,'disk_usage',lambda *_:SimpleNamespace(free=1))
    with pytest.raises(OSError,match='free disk'):install_package(package,tmp_path/'solvers',archive=archive)
    assert not list((tmp_path/'solvers').iterdir())


def test_real_public_linux_package_complete_tree(tmp_path):
    archive=os.environ.get('CAELAB_OPENCOURANT_ARCHIVE')
    if not archive:pytest.skip('Set CAELAB_OPENCOURANT_ARCHIVE to the pinned official zip.')
    result=install_package(catalog()['linux64'],tmp_path/'solvers',archive=archive)
    with zipfile.ZipFile(archive) as z:
        expected={info.filename:info for info in z.infolist() if not info.is_dir()}
        actual={str(path.relative_to(result['installation'])) for path in Path(result['root']).rglob('*') if path.is_file()}
        assert actual==set(expected)
        for name,info in expected.items():
            assert Path(result['installation'],name).stat().st_size==info.file_size
    assert result['starter'].endswith('starter_linux64_gf')
    assert result['engine'].endswith('engine_linux64_gf')
