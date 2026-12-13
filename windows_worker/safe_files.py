"""Read untrusted build outputs only through handles confined to the project."""

from contextlib import contextmanager
import os
from pathlib import Path


def verify_handle(stream, anchor):
    # Reject hard links too: lexical paths cannot identify their other names.
    if os.fstat(stream.fileno()).st_nlink != 1:
        raise ValueError('Les fichiers livrés doivent être des copies régulières, sans lien physique.')
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        import msvcrt

        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        api.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        name = ctypes.create_unicode_buffer(32768)
        length = api.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(stream.fileno()), name, len(name), 0)
        if not length or length >= len(name):
            raise ctypes.WinError(ctypes.get_last_error())
        value = name.value
        if value.startswith('\\\\?\\'):
            value = value[4:]
        actual = Path(value)
    else:
        fd = Path('/proc/self/fd') / str(stream.fileno())
        actual = fd.resolve() if fd.exists() else Path(stream.name).resolve()
    if not actual.is_relative_to(Path(anchor).absolute()):
        raise ValueError('Lecture ou écriture hors du projet Windows refusée.')


@contextmanager
def read_project(path, anchor):
    with Path(path).open('rb') as stream:
        verify_handle(stream, anchor)
        yield stream


@contextmanager
def append_project(path, anchor):
    with Path(path).open('ab') as stream:
        verify_handle(stream, anchor)
        yield stream


def write_new_source(path, anchor, content):
    path = Path(path)
    if not path.resolve().is_relative_to(Path(anchor).absolute()):
        raise ValueError('Chemin source hors du projet Windows.')
    if path.exists():
        with read_project(path, anchor) as stream:
            if stream.read() != content.encode('utf-8'):
                raise ValueError('Source existante différente ; conserver et inspecter le build interrompu.')
        return
    # Exclusive creation cannot truncate an existing broker file on a retry.
    with path.open('xb') as stream:
        verify_handle(stream, anchor)
        stream.write(content.encode('utf-8'))
