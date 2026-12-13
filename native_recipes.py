"""Shared, versioned contracts for source projects built on Windows."""

import re

import xml.etree.ElementTree as ET

from pathlib import PurePosixPath


GENERIC = ('cpp-cmake', 'rust-cargo', 'csharp-dotnet')

PROFILES = ('wezterm-ssh',) + GENERIC

RUST = '1.85.1-x86_64-pc-windows-msvc'

CONTRACTS = {
    'cpp-cmake': 'C++17/20, MSVC x64 et Windows SDK. CMakeLists.txt à la racine, cible graphique WIN32, sortie app.exe ou le nom humain demandé. Inclure dans cette cible tous les .cpp qui implémentent la logique appelée, et définir les répertoires include de chaque cible, y compris les tests. Le worker découvre la cible exécutable via la File API CMake v2 (app, nom humain ou unique cible hors tests), la compile en Release, compile toutes les cibles en Debug puis exécute ctest -C Debug --no-tests=error : les assert doivent rester actifs dans les tests. Fournir des tests métier via enable_testing()/add_test(). Lier user32/gdi32/comctl32 selon les besoins. Runtime MSVC statique par défaut via CMAKE_MSVC_RUNTIME_LIBRARY ; ne pas ajouter /MT manuellement dans CMAKE_CXX_FLAGS. Sources, en-têtes, ressources et sous-dossiers libres.',
    'rust-cargo': 'Rust 1.85.1 MSVC x64, Cargo.toml à la racine, package avec une cible binaire app ou portant le nom humain demande, src/main.rs avec #![windows_subsystem = "windows"]. Interface Win32/windows-sys, egui ou autre bibliothèque native. cargo generate-lockfile (sauf Cargo.lock fourni), cargo test --locked --release --target x86_64-pc-windows-msvc (tests unitaires, binaires, integration et documentation), puis cargo build --locked --release --bin CIBLE_DECLAREE --target x86_64-pc-windows-msvc. La cible est decouverte par cargo metadata, priorite app puis nom humain puis binaire unique ; ne pas imposer un nom interne aux sources. Le worker lie le CRT MSVC statiquement pour le livrable ; les proc-macros restent compilees pour l’hote. Fournir au moins un vrai #[test] de logique métier. Inclure Cargo.lock pour figer les dépendances.',
    'csharp-dotnet': 'SDK .NET 10, un projet graphique (App.csproj ou nom demandé, racine ou sous-dossier), TargetFramework net10.0-windows, OutputType WinExe, PlatformTarget x64. AssemblyName et titre de fenêtre respectent le nom humain demandé : par exemple kcalc donne kcalc.exe, jamais un renommage forcé en app. WPF (UseWPF=true), WinForms (UseWindowsForms=true) ou Win32 via P/Invoke direct selon la demande. Les interops directs doivent respecter le marshalling Unicode et les signatures du SDK. Projet de tests Tests/Tests.csproj EXÉCUTABLE console avec assertions métier et code de sortie non nul sur échec, séparé du projet graphique. Si le projet graphique est à la racine, exclure Tests/**/*.cs ET Tests/** des éléments WPF par défaut pour ne pas exécuter le programme de tests à la place de la fenêtre. dotnet run --project PROJET_TESTS -c Release, puis dotnet publish PROJET_APP -c Release -r win-x64 --self-contained true. Les deux projets sont découverts dans les sources ; garder des références relatives correctes. Le livrable doit ouvrir une vraie fenêtre Windows. Aucun runtime .NET requis chez le destinataire.',
}

REQUIRED = {'cpp-cmake': {'CMakeLists.txt'}, 'rust-cargo': {'Cargo.toml', 'src/main.rs'}, 'csharp-dotnet': set()}


CALCULATOR_CHECKS = (
    'initial',
    'addition',
    'subtraction',
    'multiplication',
    'division_reuse',
    'decimal',
    'clear_entry',
    'backspace',
    'error_recovery',
)


CALCULATOR_NATIVE_CHECKS = (
    'Initial display 0',
    'Fresh initial0*2=0 without prior clear',
    'All standard buttons visible and enabled',
    '2+3=5',
    '9-4=5',
    '6*7=42',
    '1/2=0.5 then +1=1.5',
    '1.5+0.5=2',
    'C clears pending operator',
    'CE preserves pending addition',
    'Backspace 123 to12',
    'Backspace single digit to0',
    'Sign of5 becomes-5',
    'Adding a negative operand',
    '50%=0.5',
    '200+10%=220',
    '200*10%=20',
    '5 squared=25',
    'sqrt9=3',
    'Inverse4=0.25',
    'Immediate chained arithmetic (2+3)*4=20',
    'Repeated equals2+3==8',
    'New digit after equals starts fresh',
    'Repeated decimal separator ignored',
    'Division byzero reports error and C recovers',
    'Negative square root reports error and C recovers',
    'Inversezero reports error and C recovers',
    'Keyboard queued keys12+3 and Enter give15',
    'Keyboard Escape clears',
    'Keyboard Backspace123 becomes12',
)


def acceptance_profile(profile, request, name=''):

    # Negative references to a starter describe what the user excludes. They

    # must not select the calculator-only acceptance contract for another app.

    positive_request = re.sub(
        r'\b(?:sans|pas\s+de|aucun(?:e)?)\s+'
        r'(?:(?:mod[eè]le|socle|base|starter)\s+(?:de\s+)?)?'
        r'(?:calculatrice|calculator|calc\.exe)\b',
        '',
        request,
        flags=re.I,
    )

    if profile == 'cpp-cmake' and (name.casefold() == 'kcalc' or re.search(r'\bcalc\.exe\b', positive_request, re.I)):
        return 'calculator-native-v2'

    if profile == 'csharp-dotnet' and (
        name.casefold() == 'kcalc' or re.search(r'\b(?:calculatrice|calculator|calc\.exe)\b', positive_request, re.I)
    ):
        return 'calculator-basic-v1'

    return ''


def acceptance_contract(profile):

    if profile == 'calculator-native-v2':
        return (
            'Recette native INDEPENDANTE obligatoire, aucun socle ni fichier d’application fourni. Les tests generes ne remplacent pas ces exigences de calcul standard. Vrais boutons Win32 accessibles et affichage principal Edit ou Static lisible ; nom et fenetre humains preserves, clavier envoye au controle ayant le focus. Fermeture WM_CLOSE et sortie0. Scenarios exacts : '
            + '; '.join(CALCULATOR_NATIVE_CHECKS)
            + '. CE efface ENTREE COURANTE a0, conserve operande gauche et operation ; ne conserve pas la valeur effacee. Pourcentage : seul50%=0.5 ; 200+10%=220 APRES egal ; 200*10%=20 APRES egal (la valeur affichee avant egal peut etre0.1). Apres egal, un nouveau chiffre demarre un calcul NEUF ; 8 puis2 sans operateur devient2, pas10. Pour tester8+2=10, le test doit explicitement saisir+. Egal repete conserve l’OPERANDE DROIT precedent, pas le dernier resultat. Pour le calcul immediat2+3*4=20, appliquer+ avant de memoriser*. La recette protege tous les cas ; ne pas contourner un echec en supprimant boutons ou tests.'
        )

    if profile == 'calculator-basic-v1':
        return 'Recette Windows indépendante obligatoire : vrais boutons accessibles via UIAutomation pour chiffres, +, -, ×/*, ÷//, =, décimale, C, CE et retour arrière. Affichage principal accessible avec AutomationId MainDisplay (WPF AutomationProperties.AutomationId ou nom du contrôle WinForms). Vérifications : affichage initial 0, 2+3=5, 9-4=5, 6×7=42, 1÷2=0.5 puis +1=1.5, 1.5+0.5=2, CE conserve une addition en cours, retour arrière 123→12, division par zéro signalée puis C rétablit 0. Ne livre pas une interface dépourvue de bouton +. Préserve tous les autres besoins humains et tests métier.'

    return ''


def dotnet_projects(files):

    projects = [p for p in files if p.lower().endswith('.csproj')]

    tests = [p for p in projects if any(part.lower() == 'tests' for part in PurePosixPath(p).parts[:-1])]

    def properties(path):

        try:
            return {e.tag.rsplit('}', 1)[-1]: (e.text or '').strip().lower() for e in ET.fromstring(files[path]).iter()}

        except ET.ParseError:
            return {}

    tests = [p for p in tests if properties(p).get('OutputType') != 'library']

    apps = [
        p
        for p in projects
        if p not in tests
        and not any(part.lower() == 'tests' for part in PurePosixPath(p).parts[:-1])
        and properties(p).get('OutputType') != 'library'
    ]

    graphical = [
        p
        for p in apps
        if properties(p).get('OutputType') == 'winexe'
        or properties(p).get('UseWPF') == 'true'
        or properties(p).get('UseWindowsForms') == 'true'
    ]

    if graphical:
        apps = graphical

    preferred = [p for p in apps if PurePosixPath(p).name.lower() == 'app.csproj']

    if len(preferred) == 1:
        apps = preferred

    if len(apps) != 1 or len(tests) != 1:
        raise ValueError(
            'C# : un seul projet graphique WinExe/WPF/WinForms et un projet console de tests dans Tests/ sont requis. Bibliothèques class Library autorisées. Candidats graphiques : '
            + ', '.join(apps)
            + ' ; tests : '
            + ', '.join(tests)
        )

    return apps[0], tests[0]


def requested_name(text):

    match = re.search(
        r"(?i)(?:s['’]appell?er|s['’]appelle|\bnom\s*[:=]|\b(?:nomm[ée]e?|appel[ée]e?|named)\b)\s*[\"'«]?([a-z][a-z0-9_.-]{0,59})",
        text,
    )

    return match[1] if match else ''


def executable_name(profile, files, name=''):

    if profile == 'csharp-dotnet':
        app, _ = dotnet_projects(files)

        tree = ET.fromstring(files[app])

        assembly = next(
            (e.text.strip() for e in tree.iter() if e.tag.rsplit('}', 1)[-1] == 'AssemblyName' and e.text),
            PurePosixPath(app).stem,
        )

        if name and assembly != name:
            raise ValueError(
                'Le nom demandé est '
                + name
                + ' : conserve AssemblyName='
                + name
                + ' dans '
                + app
                + ', sans le remplacer par app.'
            )

        name = assembly

    name = name or 'app'

    if (
        not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}', name)
        or name.endswith('.')
        or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])', name)
    ):
        raise ValueError('Nom de l’exécutable Windows invalide.')

    return name + '.exe'


def validate_sources(profile, files, complete=True):

    if profile not in GENERIC or not isinstance(files, dict) or len(files) > 200:
        raise ValueError('Profil ou arbre de sources Windows invalide (200 fichiers maximum).')

    seen = set()

    for name, content in files.items():
        if not isinstance(name, str) or not isinstance(content, str):
            raise ValueError('Chemins et contenus texte UTF-8 requis.')

        parts = PurePosixPath(name).parts

        if (
            not parts
            or len(name) > 180
            or name != '/'.join(parts)
            or any(
                not re.fullmatch(r'[A-Za-z0-9_. -]+', p)
                or p in ('.', '..')
                or p.endswith(('.', ' '))
                or p.startswith('.')
                or p.lower() in ('target', 'bin', 'obj', 'out', 'build')
                or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', p)
                for p in parts
            )
        ):
            raise ValueError('Chemin Windows non portable ou réservé : ' + name)

        if name.casefold() in seen or '\x00' in content:
            raise ValueError('Collision de chemin Windows ou contenu NUL.')

        seen.add(name.casefold())

    if sum(len(v.encode('utf-8')) for v in files.values()) > 2 * 1024 * 1024:
        raise ValueError('Révision Windows limitée à 2 Mio.')

    if complete and not REQUIRED[profile] <= set(files):
        raise ValueError('Sources manquantes : ' + ', '.join(sorted(REQUIRED[profile] - set(files))))

    if complete and profile == 'csharp-dotnet':
        dotnet_projects(files)

        for name, content in files.items():
            if name.lower().endswith(('.xaml', '.csproj')):
                try:
                    tree = ET.fromstring(content)

                except ET.ParseError as error:
                    raise ValueError(name + ' : XML invalide : ' + str(error)) from None

                if name.lower().endswith('.xaml'):
                    for element in tree.iter():
                        if sum(child.tag.rsplit('}', 1)[-1] == 'Style.Triggers' for child in element) > 1:
                            raise ValueError(
                                name
                                + ' : plusieurs Style.Triggers dans un même Style ; réunis les Trigger dans un seul bloc.'
                            )

    return files


def profile_for(text):

    value = text.lower()

    if re.search(r'c\+\+|\bcpp\b|\bcmake\b', value):
        return 'cpp-cmake'

    if re.search(r'c#|\bcsharp\b|\bc sharp\b|\bwpf\b|\bwinforms\b|\.net', value):
        return 'csharp-dotnet'

    if re.search(r'\brust\b|\bcargo\b', value):
        return 'rust-cargo'

    if re.search(r'\bssh\b|\bwezterm\b', value):
        return 'wezterm-ssh'

    return 'csharp-dotnet'
