"""Native WPF starter for the statically identified Windows Calculator launcher.

The launcher does not contain the packaged Calculator's UI/math implementation.
This is an explicit functional recreation, not recovered Microsoft source code.
"""

LAUNCHER_SHA256 = '621ba3934afc45c35a4ee16386f4da30119f39fa243e8dc8fef3491a76f829d8'
KIND = 'calculator-wpf-v1'


def for_attachments(account, user, attachments, name):
    import hashlib

    for item in attachments:
        if not isinstance(item, dict) or item.get('name', '').lower() != 'calc.exe':
            continue
        target = account.file_for(user, item.get('id'))
        if target['size'] != 49152:
            continue
        if hashlib.sha256(target['path'].read_bytes()).hexdigest() == LAUNCHER_SHA256:
            return starter(name), {'kind': KIND, 'target_sha256': LAUNCHER_SHA256, 'target_name': 'calc.exe'}
    return None, None


def starter(name='kcalc'):
    name = name or 'kcalc'
    return {
        'App/App.csproj': r'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType><TargetFramework>net10.0-windows</TargetFramework>
    <UseWPF>true</UseWPF><ImplicitUsings>enable</ImplicitUsings><Nullable>enable</Nullable>
    <PlatformTarget>x64</PlatformTarget><AssemblyName>__APP__</AssemblyName>
    <RootNamespace>KChatCalculator</RootNamespace>
  </PropertyGroup>
</Project>
'''.replace('__APP__', name),
        'App/App.xaml': r'''<Application x:Class="KChatCalculator.App"
 xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
 xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Startup="Start"/>
''',
        'App/App.xaml.cs': r'''using System.Windows;
namespace KChatCalculator;
public partial class App : Application
{
    private void Start(object sender, StartupEventArgs args)
    {
        MainWindow = new CalculatorWindow();
        MainWindow.Show();
    }
}
''',
        'App/CalculatorEngine.cs': r'''using System;
using System.Globalization;
namespace KChatCalculator;

public sealed class CalculatorEngine
{
    private string entry = "0";
    private decimal accumulator, memory, repeatOperand;
    private string? pending, repeat, error;
    private bool newEntry = true;
    public string Display => error ?? entry;
    public string Expression { get; private set; } = "";
    private static string Format(decimal value) => value.ToString("0.############################", CultureInfo.InvariantCulture);
    private decimal Value => decimal.Parse(entry, NumberStyles.Number, CultureInfo.InvariantCulture);
    public void Clear()
    {
        entry = "0"; accumulator = 0; pending = repeat = error = null;
        newEntry = true; Expression = "";
    }
    public void Press(string key)
    {
        key = key switch { "×" => "*", "÷" => "/", "−" => "-", "," => ".", "=" => "=", _ => key };
        try
        {
            if (key == "C") { Clear(); return; }
            if (key == "MC") { memory = 0; return; }
            if (key.Length == 1 && key[0] >= '0' && key[0] <= '9')
            {
                if (error != null) Clear();
                if (newEntry) { if (pending == null) {repeat = null; Expression = "";} entry = key; newEntry = false; }
                else entry = entry == "0" ? key : entry == "-0" ? "-" + key : entry + key;
                _ = Value; return;
            }
            if (key == "CE")
            {
                if (error != null) Clear();
                entry = "0"; newEntry = true; repeat = null; return;
            }
            if (error != null) return;
            if (key == ".")
            {
                if (newEntry) { if (pending == null) {repeat = null; Expression = "";} entry = "0."; newEntry = false; }
                else if (!entry.Contains('.')) entry += ".";
                return;
            }
            if (key == "⌫" || key == "DEL")
            {
                if (newEntry) return;
                entry = entry.Length > 1 ? entry[..^1] : "0";
                if (entry == "-") entry = "0";
                return;
            }
            if (key is "+" or "-" or "*" or "/")
            {
                if (pending != null && !newEntry) entry = Format(Apply(accumulator, Value, pending));
                accumulator = Value; pending = key; repeat = null; newEntry = true;
                Expression = Format(accumulator) + " " + key; return;
            }
            if (key == "=")
            {
                if (pending != null)
                {
                    repeatOperand = Value; repeat = pending;
                    Expression = Format(accumulator) + " " + pending + " " + Format(repeatOperand) + " =";
                    entry = Format(Apply(accumulator, repeatOperand, pending)); pending = null;
                }
                else if (repeat != null) entry = Format(Apply(Value, repeatOperand, repeat));
                newEntry = true; return;
            }
            if (key == "MR") { entry = Format(memory); newEntry = true; return; }
            if (key == "M+") { memory = checked(memory + Value); return; }
            if (key == "M-") { memory = checked(memory - Value); return; }
            decimal value = Value;
            switch (key)
            {
                case "±": entry = entry.StartsWith('-') ? entry[1..] : "-" + entry; return;
                case "%": value = pending is "+" or "-" ? checked(accumulator * value / 100) : value / 100; break;
                case "x²": value = checked(value * value); break;
                case "√x": if (value < 0) throw new ArithmeticException("Invalid input"); value = (decimal)Math.Sqrt((double)value); break;
                case "1/x": value = Apply(1, value, "/"); break;
                default: return;
            }
            entry = Format(value); newEntry = true; if (pending == null) repeat = null;
        }
        catch (DivideByZeroException) { error = "Division by zero"; }
        catch (OverflowException) { error = "Overflow"; }
        catch (ArithmeticException) { error = "Invalid input"; }
        catch (FormatException) { error = "Invalid input"; }
    }
    private static decimal Apply(decimal left, decimal right, string op) => op switch
    {
        "+" => checked(left + right), "-" => checked(left - right),
        "*" => checked(left * right), "/" => right == 0 ? throw new DivideByZeroException() : left / right,
        _ => throw new ArgumentException("Unknown operator")
    };
}
''',
        'App/CalculatorWindow.cs': r'''using System;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
namespace KChatCalculator;

public sealed class CalculatorWindow : Window
{
    private readonly CalculatorEngine engine = new();
    private readonly TextBox display;
    private readonly TextBlock expression;
    private static Brush Color(string value) => (Brush)new BrushConverter().ConvertFromString(value)!;
    public CalculatorWindow()
    {
        Title = "__APP__"; Width = 370; Height = 570; MinWidth = 320; MinHeight = 500;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Color("#202020"); Foreground = Brushes.White;
        FontFamily = new FontFamily("Segoe UI"); UseLayoutRounding = true;
        var root = new Grid { Margin = new Thickness(12) };
        for (int row = 0; row < 4; row++) root.RowDefinitions.Add(new RowDefinition { Height = row == 3 ? new GridLength(1, GridUnitType.Star) : GridLength.Auto });
        var mode = new TextBlock { Text = "Standard", FontSize = 19, Margin = new Thickness(3, 0, 3, 8) };
        root.Children.Add(mode);
        expression = new TextBlock { FontSize = 13, Height = 24, TextAlignment = TextAlignment.Right, Foreground = Color("#B5B5B5") };
        Grid.SetRow(expression, 1); root.Children.Add(expression);
        display = new TextBox { Name = "MainDisplay", Text = "0", IsReadOnly = true, BorderThickness = new Thickness(0),
            Background = Brushes.Transparent, Foreground = Brushes.White, FontSize = 36,
            HorizontalContentAlignment = HorizontalAlignment.Right, Padding = new Thickness(2, 2, 2, 12) };
        AutomationProperties.SetAutomationId(display, "MainDisplay");
        Grid.SetRow(display, 2); root.Children.Add(display);
        var keys = new[] {
            new[] { "MC", "MR", "M+", "M-" }, new[] { "%", "CE", "C", "⌫" },
            new[] { "1/x", "x²", "√x", "÷" }, new[] { "7", "8", "9", "×" },
            new[] { "4", "5", "6", "−" }, new[] { "1", "2", "3", "+" },
            new[] { "±", "0", ".", "=" }
        };
        var keypad = new Grid(); Grid.SetRow(keypad, 3); root.Children.Add(keypad);
        for (int column = 0; column < 4; column++) keypad.ColumnDefinitions.Add(new ColumnDefinition());
        for (int row = 0; row < keys.Length; row++)
        {
            keypad.RowDefinitions.Add(new RowDefinition());
            for (int column = 0; column < keys[row].Length; column++)
            {
                string key = keys[row][column];
                var button = new Button { Content = key, Margin = new Thickness(2), FontSize = row == 0 ? 14 : 18,
                    Foreground = Brushes.White, Background = Color(key == "=" ? "#0067C0" : key.Length == 1 && char.IsDigit(key[0]) ? "#3B3B3B" : "#303030"),
                    BorderThickness = new Thickness(0), Cursor = Cursors.Hand };
                button.Click += (_, _) => Press(key);
                Grid.SetRow(button, row); Grid.SetColumn(button, column); keypad.Children.Add(button);
            }
        }
        Content = root;
        PreviewTextInput += (_, args) =>
        {
            foreach (char ch in args.Text)
                if ("0123456789.,+-*/=%".Contains(ch)) { Press(ch.ToString()); args.Handled = true; }
        };
        PreviewKeyDown += (_, args) =>
        {
            if (Keyboard.Modifiers == ModifierKeys.Control && args.Key == Key.C)
            { Clipboard.SetText(engine.Display); args.Handled = true; return; }
            string? key = args.Key switch { Key.Enter => "=", Key.Escape => "C", Key.Delete => "CE", Key.Back => "⌫", Key.F9 => "±", _ => null };
            if (key != null) { Press(key); args.Handled = true; }
        };
        Loaded += (_, _) => display.Focus();
    }
    private void Press(string key)
    {
        engine.Press(key); display.Text = engine.Display; expression.Text = engine.Expression;
        display.FontSize = engine.Display.Length > 18 ? 20 : engine.Display.Length > 13 ? 26 : 36;
        display.CaretIndex = display.Text.Length;
    }
}
'''.replace('__APP__', name),
        'Tests/Tests.csproj': r'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0-windows</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings><Nullable>enable</Nullable><PlatformTarget>x64</PlatformTarget></PropertyGroup>
  <ItemGroup><Compile Include="../App/CalculatorEngine.cs" Link="CalculatorEngine.cs"/></ItemGroup>
</Project>
''',
        'Tests/Program.cs': r'''using KChatCalculator;
using System;
using System.Collections.Generic;

static class Program
{
    static void Input(CalculatorEngine e, string keys) { foreach (char key in keys) e.Press(key.ToString()); }
    static int Main()
    {
        var cases = new List<(string Name, Action<CalculatorEngine> Run, string Expected)> {
            ("initial", e => {}, "0"),
            ("addition", e => Input(e,"2+3="), "5"),
            ("subtraction", e => Input(e,"9-4="), "5"),
            ("multiplication", e => Input(e,"6*7="), "42"),
            ("division", e => Input(e,"1/2="), "0.5"),
            ("reuse fraction", e => Input(e,"1/2=+1="), "1.5"),
            ("decimal addition", e => Input(e,"1.5+0.5="), "2"),
            ("decimal exactness", e => Input(e,"0.1+0.2="), "0.3"),
            ("clear entry", e => {Input(e,"5+9");e.Press("CE");Input(e,"2=");}, "7"),
            ("backspace", e => {Input(e,"123");e.Press("⌫");}, "12"),
            ("division zero", e => Input(e,"1/0="), "Division by zero"),
            ("error clear", e => {Input(e,"1/0=");e.Press("C");}, "0"),
            ("new input after error", e => Input(e,"1/0=7"), "7"),
            ("sign", e => {Input(e,"5");e.Press("±");}, "-5"),
            ("percent", e => {Input(e,"50");e.Press("%");}, "0.5"),
            ("relative percent", e => {Input(e,"200+10");e.Press("%");e.Press("=");}, "220"),
            ("square", e => {Input(e,"5");e.Press("x²");}, "25"),
            ("sqrt", e => {Input(e,"9");e.Press("√x");}, "3"),
            ("sqrt negative", e => {Input(e,"9");e.Press("±");e.Press("√x");}, "Invalid input"),
            ("reciprocal", e => {Input(e,"4");e.Press("1/x");}, "0.25"),
            ("repeat equals", e => Input(e,"2+3=="), "8"),
            ("new number after result", e => Input(e,"2+3=7="), "7"),
            ("standard immediate operations", e => Input(e,"2+3*4="), "20"),
            ("leading decimal", e => Input(e,".5+1="), "1.5"),
            ("duplicate decimal", e => Input(e,"1..5"), "1.5"),
            ("memory recall", e => {Input(e,"5");e.Press("M+");e.Press("C");e.Press("MR");}, "5"),
            ("memory subtract", e => {Input(e,"5");e.Press("M+");e.Press("C");Input(e,"2");e.Press("M-");e.Press("MR");}, "3"),
            ("memory clear", e => {Input(e,"5");e.Press("M+");e.Press("MC");e.Press("MR");}, "0"),
            ("overflow", e => Input(e,"79228162514264337593543950335+1="), "Overflow")
        };
        int failed = 0;
        foreach (var test in cases)
        {
            try {
                var engine = new CalculatorEngine(); test.Run(engine);
                if (engine.Display != test.Expected) throw new Exception("Expected "+test.Expected+", actual "+engine.Display);
                Console.WriteLine("PASS: "+test.Name);
            } catch (Exception error) {failed++; Console.WriteLine("FAIL: "+test.Name+": "+error.Message);}
        }
        Console.WriteLine((cases.Count-failed)+"/"+cases.Count+" calculator business scenarios passed");
        return failed == 0 ? 0 : 1;
    }
}
''',
        'README-native.txt': '''KChat native calculator starter v1
Functional recreation for the identified Windows Calculator launcher; not recovered Microsoft source.
Native WPF interface, standard immediate arithmetic, decimal arithmetic (28-29 significant digits),
percentages, sign, square, square root, reciprocal, memory and keyboard input.
Square root uses the platform floating point square root. Scientific/programmer/converter modes are not included.
Tests are console business scenarios; independent UIAutomation is supplied by the trusted Windows worker.
Extract the complete delivery ZIP and run app/__APP__.exe, keeping its DLL files beside it.
'''.replace('__APP__', name),
    }
