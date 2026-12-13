"""Server validation of generic native Windows deliveries."""

import json
import hashlib
from pathlib import PurePosixPath
import struct
import zipfile
from native_recipes import validate_sources, CALCULATOR_CHECKS, CALCULATOR_NATIVE_CHECKS


def verify_generic(path, build, files, report):
    validate_sources(build['profile'], files)
    if (
        report.get('profile') != build['profile']
        or report.get('tests') != 'passed'
        or report.get('compiler_account') != 'KChatCompiler'
    ):
        raise ValueError('Preuves de recette Windows incomplètes.')
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = {e.filename for e in entries}
            if (
                len(names) != len(entries)
                or len(entries) > 2000
                or sum(e.file_size for e in entries) > 600 * 1024 * 1024
            ):
                raise ValueError('Archive ambiguë ou trop volumineuse.')
            folded = set()
            for name in names:
                if (
                    '\\' in name
                    or ':' in name
                    or name.startswith('/')
                    or '..' in PurePosixPath(name).parts
                    or name.casefold() in folded
                ):
                    raise ValueError('Chemin dangereux dans la livraison.')
                folded.add(name.casefold())
            executable = build.get('executable', 'app.exe') if isinstance(build, dict) else 'app.exe'
            if not {'app/' + executable, 'project.json', 'build-report.json'} <= names:
                raise ValueError('Exécutable graphique Windows absent.')
            if (
                archive.getinfo('project.json').file_size > 20000
                or archive.getinfo('build-report.json').file_size > 64000
            ):
                raise ValueError('Rapport ou manifeste trop volumineux.')
            manifest = json.loads(archive.read('project.json'))
            if (
                any(manifest.get(k) != build[k] for k in ('project', 'revision', 'profile'))
                or manifest.get('source_sha256') != report['source_sha256']
            ):
                raise ValueError('Manifeste différent du projet demandé.')
            if json.loads(archive.read('build-report.json')) != report:
                raise ValueError('Rapport livré différent du résultat.')
            source_names = {n[8:] for n in names if n.startswith('sources/')}
            if source_names != set(files):
                raise ValueError('Arbre de sources différent de la révision.')
            for name, content in files.items():
                if archive.getinfo('sources/' + name).file_size != len(content.encode('utf-8')) or archive.read(
                    'sources/' + name
                ) != content.encode('utf-8'):
                    raise ValueError('Source livrée altérée : ' + name)
            if isinstance(build, dict) and build.get('runtime_required'):
                proof = report.get('native_runtime', {})
                if (
                    not all(proof.get(k) is True for k in ('success', 'native_window'))
                    or proof.get('executable') != executable
                ):
                    raise ValueError('Ouverture réelle de la fenêtre native non prouvée.')
                title = proof.get('window_title', '')
                requested = build.get('application_name', '')
                if (
                    not isinstance(title, str)
                    or not title.strip()
                    or title in ('CiceroUIWndFrame', 'Default IME', 'MSCTFIME UI')
                    or (requested and requested.casefold() not in title.casefold())
                ):
                    raise ValueError('Le titre de la fenêtre ne respecte pas le nom de l’application demandé.')
                if hashlib.sha256(archive.read('app/' + executable)).hexdigest() != proof.get('executable_sha256'):
                    raise ValueError('La fenêtre testée utilise un autre exécutable.')
                if build['profile'] == 'csharp-dotnet':
                    dll = 'app/' + str(PurePosixPath(executable).with_suffix('.dll'))
                    if dll not in names or hashlib.sha256(archive.read(dll)).hexdigest() != proof.get(
                        'managed_application_sha256'
                    ):
                        raise ValueError('La fenêtre testée utilise une autre application .NET.')
            if isinstance(build, dict) and build.get('acceptance_profile'):
                qa = report.get('functional_qa', {})
                required = {
                    'calculator-basic-v1': CALCULATOR_CHECKS,
                    'calculator-native-v2': CALCULATOR_NATIVE_CHECKS,
                }.get(build['acceptance_profile'])
                if (
                    not required
                    or qa.get('profile') != build['acceptance_profile']
                    or qa.get('success') is not True
                    or qa.get('failures')
                    or set(qa.get('checks', [])) != set(required)
                ):
                    raise ValueError('Recette fonctionnelle indépendante de calculatrice absente ou échouée.')
                if build['acceptance_profile'] == 'calculator-native-v2' and (
                    qa.get('normal_close') is not True
                    or qa.get('application_exit_code') != 0
                    or qa.get('application_requested_visible') is not True
                ):
                    raise ValueError('Fermeture normale de la calculatrice native non prouvée.')
                if hashlib.sha256(archive.read('app/' + executable)).hexdigest() != qa.get('executable_sha256'):
                    raise ValueError('La recette fonctionnelle porte sur un autre exécutable.')
                if build['profile'] == 'csharp-dotnet' and hashlib.sha256(
                    archive.read('app/' + str(PurePosixPath(executable).with_suffix('.dll')))
                ).hexdigest() != qa.get('managed_application_sha256'):
                    raise ValueError('La recette fonctionnelle porte sur une autre application .NET.')
            with archive.open('app/' + executable) as stream:
                head = stream.read(64)
                if len(head) != 64 or head[:2] != b'MZ':
                    raise ValueError('Faux exécutable Windows.')
                offset = struct.unpack_from('<I', head, 60)[0]
                if offset > 1024 * 1024:
                    raise ValueError('En-tête PE invalide.')
                stream.seek(offset)
                pe = stream.read(96)
                if (
                    len(pe) != 96
                    or pe[:4] != b'PE\0\0'
                    or struct.unpack_from('<H', pe, 4)[0] != 0x8664
                    or struct.unpack_from('<H', pe, 92)[0] != 2
                ):
                    raise ValueError('PE graphique x64 requis.')
    except (zipfile.BadZipFile, KeyError, UnicodeError) as error:
        raise ValueError('Archive Windows invalide : ' + str(error)) from None
