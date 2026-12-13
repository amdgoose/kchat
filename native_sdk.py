"""Versioned SDK reference, never application sources or a project template.



Facts checked against Microsoft's Windows SDK/.NET documentation and the

published windows-sys 0.59.0 bindings (MSRV 1.60, worker Rust 1.85.1).

Kept separate from human requirements: this is guidance, not permission to

change the requested framework, features, tests or application name.

"""

import re


CPP = '''REFERENCE C++17 / MSVC 19.44 / CMAKE 3.28, SANS PROJET NI SOURCE APPLICATIVE

https://cmake.org/cmake/help/v3.28/prop_tgt/OUTPUT_NAME.html

https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowtextw

https://learn.microsoft.com/en-us/cpp/build/reference/utf-8-set-source-and-executable-character-sets-to-utf-8

Le worker decouvre la cible executable dans la File API CMake v2 : priorite a app, puis au nom humain demande, puis a une seule cible graphique non ambigue (hors tests). La propriete OUTPUT_NAME peut conserver le nom humain. WIN32 est une option de add_executable, pas WIN3AP. Fournir un point d'entree graphique reel et des cibles de tests distinctes. Le contrat du worker prevaut sur une suggestion de contrat conservee dans les observations du modele de chat.

Le programme graphique et les tests doivent tous deux lier les vraies implementations de la logique : soit une bibliotheque partagee par les deux cibles, soit les memes fichiers .cpp ajoutes aux deux cibles. Un repertoire include ne lie aucun .cpp ; LNK2019/LNK1120 dans les tests peut venir de cette omission. Les tests console ne doivent pas lier le point d'entree graphique. Garder les verifications actives en configuration Debug, sans NDEBUG ni remplacement par de simples messages de succes. Preferer un lanceur qui execute tous les scenarios independants et collecte leurs echecs avant de sortir avec un code non nul ; un assert abortant au premier echec cache les autres defauts au reparateur. Si assert est utilise, il doit rester actif. Les tests ne doivent jamais dupliquer une fausse implementation de la logique.

Initialiser explicitement tous les membres de l’etat (valeurs, operateur, drapeaux, chaine initiale), pas seulement le texte du controle affiche. Les intervalles GNU dans case ne sont pas du C++17 MSVC : utiliser une condition de plage ou des case individuels. VK_0/VK_9 ne sont pas des constantes Windows : les chiffres du clavier principal utilisent les codes 0x30 a 0x39 (caracteres 0-9), le pave utilise VK_NUMPAD0 a VK_NUMPAD9.

Un membre de donnees et une methode ne peuvent pas porter le meme identifiant dans une classe C++. Corriger la declaration, les initialisations et tous les acces ensemble, sans remplacer une methode par un pointeur de membre pour masquer C2365/C3867.

Toutes les API suffixees W utilisent wchar_t/UTF-16 : SetWindowTextW attend LPCWSTR. std::string::c_str() retourne const char*, pas wchar_t*. Employer std::wstring cote UI ou une conversion explicite correcte avant l'appel ; jamais un reinterpret_cast. Les types et declarations doivent rester identiques dans l'en-tete, l'implementation, l'UI et les tests. Inclure <cmath> pour sqrt et <algorithm> pour min/max.

Sources fournies UTF-8 : ajouter /utf-8 aux cibles MSVC, et UNICODE/_UNICODE pour les alias Windows. Eviter le melange accidentel des API A/W. Utiliser NOMINMAX si les macros Windows interferent avec std::min/std::max. Ne pas redefinir manuellement les fonctions Windows deja declarees par windows.h. Laisser la valeur du runtime MSVC statique fournie par le worker ; ne pas ajouter un flag /MT concurrent.

Le clavier est envoye au controle ayant le focus, pas automatiquement au parent : apres un clic sur un bouton, conserver une gestion coherente des touches (accelerateurs, traitement des messages enfants ou focus approprie). Afficher soi-meme la fenetre et fermer normalement via WM_DESTROY/PostQuitMessage(0). La logique de production doit etre appelee par les vrais boutons et par les tests, jamais recopiee dans une simulation de test.

'''


WIN32 = '''REFERENCE SDK WIN32 x64 (documentation technique, aucun code applicatif fourni)

Sources : https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-wndclassw

https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createwindowexw

https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getdlgitem

ABI : HWND/HINSTANCE/HMENU/HICON/HCURSOR/HBRUSH sont des pointeurs 64 bits ; UINT/DWORD/BOOL/LONG restent 32 bits ; WPARAM unsigned pointer, LPARAM/LRESULT signed pointer ; ATOM ushort.

WNDCLASSW, ordre des champs : style UINT, lpfnWndProc WNDPROC, cbClsExtra int, cbWndExtra int, hInstance HINSTANCE, hIcon HICON, hCursor HCURSOR, hbrBackground HBRUSH, lpszMenuName LPCWSTR, lpszClassName LPCWSTR. Alignement natif, pas Pack=1.

MSG : hwnd HWND, message UINT, wParam WPARAM, lParam LPARAM, time DWORD, pt POINT(x LONG,y LONG), lPrivate DWORD.

USER32 : RegisterClassW(pointer WNDCLASSW)->ATOM ; CreateWindowExW(DWORD exStyle,LPCWSTR class,LPCWSTR title,DWORD style,int x,int y,int width,int height,HWND parent,HMENU menu,HINSTANCE instance,void* param)->HWND ; GetMessageW(pointer MSG,HWND,UINT,UINT)->int ; TranslateMessage(pointer MSG)->BOOL ; DispatchMessageW(pointer MSG)->LRESULT ; DefWindowProcW(HWND,UINT,WPARAM,LPARAM)->LRESULT ; PostQuitMessage(int)->void ; ShowWindow(HWND,int)->BOOL ; DestroyWindow(HWND)->BOOL ; GetDlgItem(HWND,int)->HWND ; GetWindowTextW(HWND,UTF16 output,int capacity)->int ; SetWindowTextW(HWND,LPCWSTR)->BOOL.

KERNEL32 : GetModuleHandleW(LPCWSTR nullable)->HMODULE ; GetLastError()->DWORD.

GetDlgItem existe SANS suffixe W : il ne manipule pas de texte. Ne pas inventer GetDlgItemW. GetMessageW est signe : >0 message, 0 WM_QUIT, -1 erreur.

WS_OVERLAPPEDWINDOW=0x00CF0000 ; WS_CHILD=0x40000000 ; WS_VISIBLE=0x10000000 ; WS_BORDER=0x00800000 ; WS_TABSTOP=0x00010000 ; ES_READONLY=0x00000800 ; CW_USEDEFAULT=-2147483648 ; WM_COMMAND=0x0111 ; WM_DESTROY=2 ; BN_CLICKED=0 ; SW_SHOWNORMAL=1.

WM_COMMAND : LOWORD(wParam)=identifiant, HIWORD(wParam)=notification. Les textes s'obtiennent depuis les handles des controles, pas depuis la fenetre parente. GetWindowTextW retourne le nombre de caracteres utiles SANS terminateur zero.

Fermeture normale : WM_CLOSE laisse DefWindowProcW detruire la fenetre, WM_DESTROY envoie PostQuitMessage(0). Toujours deleguer les messages non traites a DefWindowProcW, notamment WM_NCCREATE ; retourner 0 pour TOUS les messages empeche CreateWindowExW de reussir.

Distinguer fenetre parente et controles enfants. Une saisie editable ne porte PAS ES_READONLY. La fenetre et ses controles doivent demander leur affichage eux-memes, sans aide du banc de test.

Verifier les retours RegisterClassW et CreateWindowExW et signaler immediatement le nom de l'API + GetLastError en cas d'echec (stderr, code de sortie non nul) plutot que quitter silencieusement. N'ajouter que les API reellement utilisees.

'''


RUST = '''REFERENCE RUST MSVC 1.85.1

Bindings Microsoft de reference : https://github.com/microsoft/windows-rs ; release https://crates.io/crates/windows-sys/0.59.0 .

Pour un nouveau projet Win32 sans contrainte contraire de l'utilisateur, preferer windows-sys version EXACTE =0.59.0 : evite de reinventer les declarations extern et les structures. Features necessaires a la fenetre classique : Win32_Foundation, Win32_Graphics_Gdi, Win32_System_LibraryLoader, Win32_UI_WindowsAndMessaging. Win32_Graphics_Gdi rend WNDCLASSW disponible.

Ne pas melanger les conventions de windows (wrappers Result/PCWSTR/HWND) et windows-sys (ABI brute). En windows-sys 0.59.0 : HWND/HINSTANCE/HMODULE/HMENU sont des pointeurs *mut c_void (null_mut(), .is_null()), PCWSTR=*const u16 (null() si absent), WNDPROC=Option<unsafe extern "system" fn(HWND,u32,usize,isize)->isize>. lpfnWndProc recoit Some(callback). RegisterClassW renvoie u16, CreateWindowExW directement HWND, GetMessageW i32. Les styles WS_* sont u32, ES_* sont i32 : caster ES_* as u32 dans les combinaisons de styles. CW_USEDEFAULT est deja fourni ; ne pas ecrire un litteral i32 qui deborde.

Imports : Foundation pour HWND/HINSTANCE/WPARAM/LPARAM/LRESULT/GetLastError ; UI::WindowsAndMessaging pour fenetres/constantes/MSG/WNDCLASSW ; System::LibraryLoader pour GetModuleHandleW ; Graphics::Gdi si HBRUSH necessaire.

Textes : encoder en UTF16 et ajouter zero ; garder le buffer vivant pendant l'appel ; ne jamais caster un pointeur ASCII en PCWSTR. Importer la logique depuis le nom de la bibliotheque Cargo effectivement declaree ; nommer le binaire interne app. Respecter l'edition Rust declaree et mettre les appels unsafe dans un contexte unsafe. Une erreur texte litterale retournee depuis une fonction a plusieurs entrees empruntees utilise &'static str.

'''


CSHARP = '''REFERENCE .NET 10 / C#

https://learn.microsoft.com/en-us/dotnet/standard/native-interop/best-practices

Pour WPF/WinForms utiliser leurs SDK et widgets ; pour P/Invoke direct appliquer les regles ABI suivantes. Ces indications ne changent pas le framework exige par l'utilisateur.

DllImport : sur TOUTES les API W avec string/StringBuilder, CharSet=CharSet.Unicode ET ExactSpelling=true. Le suffixe W du nom ne regle PAS le marshalling par defaut. WNDCLASSW avec champs string exige aussi StructLayout Sequential, CharSet.Unicode ; alternative : pointeurs UTF16 explicitement alloues et conserves pendant l'appel. Toutes les API indiquant GetLastError exigent SetLastError=true, puis Marshal.GetLastWin32Error avant tout autre appel. Signatures WNDPROC : nint retour, nint hwnd, uint msg, nuint wParam, nint lParam ; convention Winapi.

Callback : delegate specifique annote UnmanagedFunctionPointer(CallingConvention.Winapi), instance racinee dans un champ static readonly ; Marshal.GetFunctionPointerForDelegate(instance) donne le pointeur lpfnWndProc. Un groupe de methodes ne peut pas etre caste en nint. Ne pas utiliser System.Delegate comme type du champ.

SDK .csproj : App/ et Tests/ freres ; les fichiers .cs du dossier sont inclus PAR DEFAUT. Soit garder le glob sans Compile Include redondant, soit EnableDefaultCompileItems=false et lister tous les fichiers. Les tests console peuvent lier seulement la logique App avec Compile Include et Link ; ne pas referencer le WinExe autonome par ProjectReference. Les tests ne doivent jamais etre le point d'entree graphique. Nettoyer uniquement les inclusions erronees, conserver les assertions.

Publication P/Invoke leger : WinExe net10.0-windows x64 autonome, PublishTrimmed=true TrimMode=link ; conserver le marshalling runtime pour DllImport/delegates. Ne pas activer PublishAot ou DisableRuntimeMarshalling sans reecrire correctement les interops compatibles. WPF/WinForms : ne pas activer le trimming non pris en charge.

Quand l'executable sort avec code 0 sans fenetre, verifier EN PREMIER les codes de retour natifs, l'encodage Unicode, la structure WNDCLASSW et WM_NCCREATE/DefWindowProcW. Une mauvaise inclusion des tests n'est une cause prouvee que si le compilateur/les sources la confirment. Ne pas ajouter un STAThread ou modifier les tests au hasard pour masquer un echec Win32.

'''


NWG = '''REFERENCE FRAMEWORK RUST NATIF : native-windows-gui 1.0.13 et native-windows-derive 1.0.5

Documentation : https://gabdube.github.io/native-windows-gui/native-windows-docs/derive.html

https://docs.rs/native-windows-gui/1.0.13/native_windows_gui/struct.TextInput.html

Pour une nouvelle interface de widgets Windows classiques sans framework impose, preferer ce toolkit natif aux declarations Win32 recopiees a la main. Respecter tout autre framework explicitement exige. Ceci est une reference API, aucun projet ni formulaire preecrit n'est fourni.

Versions Cargo exactes recommandees : native-windows-gui =1.0.13 et native-windows-derive =1.0.5. Pour Window, TextInput, Button et Label seuls, default-features=false est possible sur native-windows-gui (ces widgets sont toujours disponibles).

Alias usuels nwg pour native_windows_gui et nwd pour native_windows_derive. Le derive nwd::NwgUi implemente automatiquement le trait nwg::NativeUi ; importer ce trait pour appeler build_ui. Ne PAS reecrire manuellement la meme implementation du trait.

La structure de formulaire contient les widgets nwg::Window, nwg::TextInput, nwg::Button et nwg::Label selon les besoins, derive Default et NwgUi ; les attributs nwg_control emploient les parametres des builders documentes. Fenetre : title, size tuple, position tuple, flags WINDOW|VISIBLE. Chaque enfant indique parent et sa position/taille. TextInput : text, readonly (bool), limit, focus. TextInput::text(&self) retourne String, set_text(&self,&str) modifie le texte ; le resultat peut etre readonly=true et reste modifiable par le programme. Label et Button utilisent text, pas title.

Les attributs nwg_events associent OnButtonClick a une methode &self ; OnWindowClose doit appeler nwg::stop_thread_dispatch(). Initialiser nwg::init(), construire le formulaire par NativeUi::build_ui(Default::default()), conserver sa valeur vivante puis appeler nwg::dispatch_thread_events(). Ne pas fermer la fenetre en fin d'une fonction locale avant la boucle d'evenements. Pas de boite de dialogue bloquante lors de la fermeture.

Aucun extern Win32, WNDCLASS, procedure de fenetre ou boucle GetMessage manuels n'est necessaire avec ce framework. Ne pas inventer de methodes NWG : utiliser les builders et evenements documentes. Syntaxe de la macro : nwg_events(OnButtonClick: [NomDuType::methode]). Le chemin est Type::methode, jamais self.methode, ni un simple nom de methode. OnClick n'est pas un evenement NWG : utiliser OnButtonClick.

Architecture des tests : ecrire la logique metier reelle dans src/lib.rs, l'appeler depuis le gestionnaire du bouton ET depuis les tests. Les tests ne doivent pas reimplementer une copie de cette logique dans tests/. Cargo execute toutes les cibles de tests (bibliotheque, binaire et integration). Le binaire interne reste app et src/main.rs utilise le sous-systeme windows. Ne pas inventer Cargo.lock : le worker resout et fournit le lock des vraies dependances.

'''


NWG_MANUAL = '''REFERENCE API RUST NATIVE-WINDOWS-GUI 1.0.13 : BUILDERS MANUELS, SANS MACROS DE DERIVATION

https://docs.rs/native-windows-gui/1.0.13/native_windows_gui/fn.full_bind_event_handler.html

https://docs.rs/native-windows-gui/1.0.13/native_windows_gui/struct.TextInputBuilder.html

https://github.com/gabdube/native-windows-gui

Ce toolkit construit de vrais widgets Win32. Aucun formulaire applicatif preecrit n'est fourni. Pour une nouvelle interface classique sans contrainte de framework, preferer ces builders documentes aux declarations FFI recopiees. Respecter tout autre framework explicitement exige.

Dependance Cargo native-windows-gui version =1.0.13, default-features=false possible pour Window, TextInput, Button et Label. Aucune dependance native-windows-derive n'est necessaire. Ne pas ajouter NwgUi, derive, nwg_control, nwg_events, NativeUi ou build_ui pour des builders manuels.

Alias : importer native_windows_gui as nwg. L'alias n'existe pas tant qu'il n'est pas declare par use. Les widgets implementent Default ; les construire via Type::builder().parametres(...).build(&mut widget), qui renvoie Result<(),NwgError>.

WindowBuilder : title(&str), size((u32,u32)), position((i32,i32)), flags(WindowFlags::WINDOW | WindowFlags::VISIBLE). LabelBuilder et ButtonBuilder : text(&str), size, position, parent(&window). TextInputBuilder : text(&str), readonly(bool), size, position, parent(&window), focus(bool), limit(u32). TextInput::text(&self)->String ; TextInput::set_text(&self,&str) modifie le texte meme si readonly=true. Garder les tailles positives et une vraie fenetre visible.

Evenements : full_bind_event_handler(handle: &ControlHandle, callback: F)->EventHandler, avec F: Fn(Event, EventData, ControlHandle)+'static. Event::OnButtonClick, Event::OnWindowClose ; pas OnClick. Le parametre handle de la callback se compare a widget.handle. OnWindowClose doit appeler stop_thread_dispatch(). Pas de dialogue bloquant a la fermeture. dispatch_thread_events() execute la boucle.

IMPORTANT : brancher full_bind_event_handler sur la FENETRE RACINE pour recevoir les notifications OnButtonClick de ses enfants ; le WM_COMMAND est recu par le parent. Un handler branche seulement sur le bouton n'intercepte pas cette notification parentale. Filtrer ensuite le handle du bouton dans la callback. Conserver les EventHandler et les unbind a la fermeture.

Les widgets NWG (Window, TextInput, Button) n'implementent pas Clone. Pour les partager, utiliser Rc::clone sur un Rc, jamais Widget::clone. Dans un builder generique parent(), fournir &Window ; si la fenetre est deja dans un Rc, utiliser window.as_ref() ou &*window, car &Rc<Window> n'implemente pas Into<ControlHandle>.

Possession Rust : construire les widgets mutables puis les garder vivants pendant dispatch_thread_events(). La callback est 'static : elle doit posseder les widgets qu'elle utilise (move) ou des Rc clones, pas des references vers des variables locales. Si la fenetre est empruntee pour full_bind_event_handler(&window.handle,...), capturer un CLONE de son Rc dans la closure, pas deplacer ce meme window emprunte. Les set_text prennent &self, pas &mut self : Rc/closure Fn suffisent, aucun RefCell n'est impose. Conserver le EventHandler puis unbind_event_handler(&handler) apres la boucle ; ne pas detruire les widgets avant leur utilisation.

Demarrage : init()->Result, traiter son erreur ; construire effectivement TOUS les widgets et enregistrer les evenements, puis dispatch_thread_events(). Pas de WNDCLASS ou GetMessage maison. Aucun code d'application ni squelette a copier n'est fourni ici.

Logique de production : l'ecrire dans src/lib.rs et l'appeler depuis le bouton ET les tests. Le crate de bibliotheque porte le nom Cargo du package (ou [lib].name), il est importe comme crate EXTERNE dans src/main.rs : crate:: signifie le binaire courant, pas sa bibliotheque. Ne pas dupliquer la logique dans les tests. Cargo execute les tests unitaires, binaires, integration et documentation. Le worker accepte la cible binaire declaree app ou le nom humain, et conserve le nom humain du livrable.

'''


def sdk_reference(profile, source_text=''):

    if profile == 'cpp-cmake':
        return WIN32 + '\n' + CPP

    if profile == 'rust-cargo':
        if re.search(r'native[-_]windows[-_]gui', source_text, re.I):
            if re.search(r'builders manuels|sans macros', source_text, re.I):
                return NWG_MANUAL

            return NWG if re.search(r'native[-_]windows[-_]derive|NwgUi', source_text) else NWG_MANUAL

        if not re.search(
            r'windows[-_]sys|extern\s+"system"|standard\s+uniquement|aucune\s+dependance', source_text, re.I
        ):
            return NWG_MANUAL

        return WIN32 + '\n' + RUST

    if profile == 'csharp-dotnet':
        return WIN32 + '\n' + CSHARP

    return ''
