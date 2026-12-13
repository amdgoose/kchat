import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from windows_worker import sdk_probe


class SdkProbeTests(unittest.TestCase):
    def test_cpp_reference_covers_real_build_and_text_contracts_without_app_sources(self):
        from native_sdk import sdk_reference

        reference = sdk_reference('cpp-cmake', '')
        for term in ('OUTPUT_NAME', 'LNK2019', 'LPCWSTR', '/utf-8', 'NDEBUG', 'focus'):
            self.assertIn(term, reference)
        for app_specific in ('kcalc', 'Calculator::', 'int WINAPI WinMain', 'int main('):
            self.assertNotIn(app_specific, reference)

    def test_exact_entrypoint_alias_and_return_attributes_are_resolved(self):
        text = '[DllImport("user32", EntryPoint="GetDlgItem", ExactSpelling=true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern nint Alias(nint h, int id);'
        entry = list(sdk_probe.declarations(text))[0]
        self.assertEqual(entry['dll'], 'user32.dll')
        self.assertEqual(entry['symbol'], 'GetDlgItem')
        self.assertEqual(entry['candidates'], ['GetDlgItem'])
        self.assertFalse(list(sdk_probe.declarations(text.replace('user32', 'custom_untrusted'))))

    def test_missing_export_is_identified_without_calling_generated_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'Interop.cs').write_text(
                '[DllImport("user32.dll", ExactSpelling=true)] static extern void PostQuitMessageW(int code);'
            )

            class Library:
                PostQuitMessage = object()

            output = io.StringIO()
            with (
                patch.object(sdk_probe.ctypes, 'WinDLL', return_value=Library(), create=True),
                patch.dict(sdk_probe.os.environ, {'SystemRoot': 'C:/Windows'}),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(sdk_probe.csharp(root), 1)
            self.assertIn('PostQuitMessageW', output.getvalue())
            self.assertIn('Export existant verifie : PostQuitMessage', output.getvalue())

    def test_unicode_marshalling_is_checked_separately_from_export_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'Interop.cs'
            text = '[DllImport("user32.dll", ExactSpelling=true)] static extern nint CreateWindowExW(uint style, string title);'

            class Library:
                CreateWindowExW = object()

            with (
                patch.object(sdk_probe.ctypes, 'WinDLL', return_value=Library(), create=True),
                patch.dict(sdk_probe.os.environ, {'SystemRoot': 'C:/Windows'}),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                path.write_text(text)
                self.assertEqual(sdk_probe.csharp(root), 1)
                path.write_text(text.replace('ExactSpelling=true', 'ExactSpelling=true, CharSet=CharSet.Unicode'))
                self.assertEqual(sdk_probe.csharp(root), 0)

    def test_rust_lookup_uses_resolved_crate_namespace_for_unresolved_symbol(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cargo = root / 'cargo'
            module = cargo / 'registry/src/index/windows-sys-0.59.0/src/Windows/Win32/Graphics/Gdi'
            module.mkdir(parents=True)
            (module / 'mod.rs').write_text(
                'windows_targets::link!("user32.dll" "system" fn UpdateWindow(hwnd: HWND) -> BOOL);'
            )
            log = root / 'build.log'
            log.write_text('error: unresolved import `windows_sys::Win32::UI::WindowsAndMessaging::UpdateWindow`')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(sdk_probe.rust(root, cargo, log), 0)
            self.assertIn('windows_sys::Win32::Graphics::Gdi', output.getvalue())
            self.assertIn('fn UpdateWindow', output.getvalue())
