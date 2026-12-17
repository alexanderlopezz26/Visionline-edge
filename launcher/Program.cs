using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace VisionLine.Launcher
{
    internal static class NativeTheme
    {
        private const int DWMWA_USE_IMMUTABLE_DARK_MODE = 20;
        private const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
        private const int DWMWCP_ROUND = 2;

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        public static bool IsWindowsDarkMode()
        {
            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"))
                {
                    if (key != null)
                    {
                        object val = key.GetValue("AppsUseLightTheme");
                        if (val is int)
                        {
                            return ((int)val) == 0;
                        }
                    }
                }
            }
            catch { }
            return false;
        }

        public static void ApplyWindowChrome(IntPtr handle, bool dark, bool roundCorners)
        {
            if (handle == IntPtr.Zero) { return; }
            try
            {
                int useDark = dark ? 1 : 0;
                DwmSetWindowAttribute(handle, DWMWA_USE_IMMUTABLE_DARK_MODE, ref useDark, sizeof(int));
            }
            catch { }

            if (roundCorners)
            {
                try
                {
                    int pref = DWMWCP_ROUND;
                    DwmSetWindowAttribute(handle, DWMWA_WINDOW_CORNER_PREFERENCE, ref pref, sizeof(int));
                }
                catch { }
            }
        }
    }

    internal static class Program
    {
        private const string SingleInstanceMutexName = "Local\\VisionLineEdgeQA_Portable_Mutex_v1";
        private const string ActivateEventName = "Local\\VisionLineEdgeQA_Portable_Activate_v1";

        [STAThread]
        private static int Main(string[] args)
        {
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            bool selfTest = false;
            bool testMenu = false;
            string cliDataDir = "";
            string screenshotDir = "";

            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--self-test", StringComparison.OrdinalIgnoreCase))
                {
                    selfTest = true;
                }
                else if (string.Equals(args[i], "--test-menu", StringComparison.OrdinalIgnoreCase))
                {
                    testMenu = true;
                }
                else if (string.Equals(args[i], "--screenshot-menu", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    screenshotDir = args[++i];
                }
                else if (string.Equals(args[i], "--data-dir", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
                {
                    cliDataDir = args[++i];
                }
            }

            if (testMenu)
            {
                return RunMenuStressTest(screenshotDir);
            }

            string portableRoot = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'));
            string pythonExe = Path.Combine(portableRoot, "runtime", "python.exe");
            string appDir = Path.Combine(portableRoot, "app");
            string serverScript = Path.Combine(appDir, "visionline_server.py");

            if (selfTest)
            {
                return RunSelfTest(portableRoot, pythonExe, serverScript, cliDataDir);
            }

            if (!File.Exists(pythonExe) || !File.Exists(serverScript))
            {
                MessageBox.Show(
                    "VisionLine portable package is incomplete.\n\nMissing runtime\\python.exe or app\\visionline_server.py.\nExtract the complete ZIP archive before launching.",
                    "VisionLine Edge QA",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 2;
            }

            bool createdNew;
            using (var mutex = new Mutex(true, SingleInstanceMutexName, out createdNew))
            {
                if (!createdNew)
                {
                    try
                    {
                        using (EventWaitHandle activate = EventWaitHandle.OpenExisting(ActivateEventName))
                        {
                            activate.Set();
                        }
                    }
                    catch { }
                    return 0;
                }

                string dataDir = ResolveDataDir(portableRoot, cliDataDir);
                Directory.CreateDirectory(dataDir);

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new VisionLineAppContext(portableRoot, pythonExe, serverScript, dataDir));
                return 0;
            }
        }

        private static string ResolveDataDir(string portableRoot, string cliDataDir)
        {
            if (!string.IsNullOrWhiteSpace(cliDataDir))
            {
                return Path.GetFullPath(cliDataDir);
            }
            string envDir = Environment.GetEnvironmentVariable("VISIONLINE_DATA_DIR");
            if (!string.IsNullOrWhiteSpace(envDir))
            {
                return Path.GetFullPath(envDir);
            }
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrWhiteSpace(localAppData))
            {
                return Path.Combine(localAppData, "VisionLineEdgeQA");
            }
            return Path.Combine(portableRoot, "data");
        }

        private static int RunMenuStressTest(string screenshotDir)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            int invoked = 0;
            var entries = new List<ModernMenuEntry>
            {
                ModernMenuEntry.Action("Open VisionLine Window", "\uE8A7", delegate { invoked++; }, true, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action("Station & Cluster Status...", "\uE9D2", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("PostgreSQL Cluster & Profiles...", "\uE968", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("Remote Access (Cloudflare)...", "\uE774", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("System Diagnostics...", "\uE9D9", delegate { invoked++; }, false, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action("Open Data Folder", "\uE8B7", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("Open Server Logs", "\uE8A5", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("Open in External Browser", "\uE774", delegate { invoked++; }, false, false),
                ModernMenuEntry.Action("Restart VisionLine Service", "\uE72C", delegate { invoked++; }, false, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action("Stop VisionLine and Exit", "\uE7E8", delegate { invoked++; }, false, true)
            };

            using (var menu = new ModernTrayMenu(entries))
            {
                Rectangle wa = Screen.PrimaryScreen.WorkingArea;
                Point[] anchors = new[]
                {
                    new Point(wa.Right - 40, wa.Bottom - 5),
                    new Point(wa.Left + 10, wa.Top + 10),
                    new Point(wa.Left + 10, wa.Bottom - 5),
                    new Point(wa.Right - 10, wa.Top + 10),
                    new Point(wa.Left + wa.Width / 2, wa.Bottom - 2)
                };

                for (int cycle = 0; cycle < 40; cycle++)
                {
                    bool dark = (cycle % 2 == 0);
                    Point anchor = anchors[cycle % anchors.Length];
                    menu.ApplyThemeOverride(dark);
                    menu.ShowAt(anchor);
                    Application.DoEvents();

                    if (!menu.Visible) { return 11; }
                    if (menu.Left < wa.Left || menu.Top < wa.Top || menu.Right > wa.Right || menu.Bottom > wa.Bottom)
                    {
                        return 12;
                    }

                    if (!string.IsNullOrEmpty(screenshotDir) && cycle < 2)
                    {
                        Directory.CreateDirectory(screenshotDir);
                        string file = Path.Combine(screenshotDir, dark ? "tray-menu-dark.png" : "tray-menu-light.png");
                        menu.SaveRenderToFile(file);
                    }

                    if (cycle % 3 == 0)
                    {
                        menu.SimulateEscape();
                    }
                    else
                    {
                        menu.Hide();
                    }
                    Application.DoEvents();
                    if (menu.Visible) { return 13; }
                }
            }
            return 0;
        }

        private static int RunSelfTest(string portableRoot, string pythonExe, string serverScript, string cliDataDir)
        {
            if (!File.Exists(pythonExe) || !File.Exists(serverScript))
            {
                return 2;
            }
            string dataDir = ResolveDataDir(portableRoot, cliDataDir);
            Directory.CreateDirectory(dataDir);

            int port = FindFreePort(8765);
            string token = GenerateRandomToken();
            Process proc = null;

            try
            {
                var psi = new ProcessStartInfo(pythonExe)
                {
                    Arguments = string.Format("\"{0}\" --data-dir \"{1}\" --port {2} --control-token \"{3}\"", serverScript, dataDir, port, token),
                    WorkingDirectory = Path.GetDirectoryName(serverScript),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardError = true,
                    RedirectStandardOutput = true
                };
                var stderrBuf = new StringBuilder();
                proc = Process.Start(psi);
                proc.OutputDataReceived += (s, e) => { if (e.Data != null) { lock (stderrBuf) { stderrBuf.AppendLine("[OUT] " + e.Data); } } };
                proc.ErrorDataReceived += (s, e) => { if (e.Data != null) { lock (stderrBuf) { stderrBuf.AppendLine("[ERR] " + e.Data); } } };
                proc.BeginOutputReadLine();
                proc.BeginErrorReadLine();

                string healthUrl = string.Format("http://127.0.0.1:{0}/healthz/", port);
                bool responded = false;
                var sw = Stopwatch.StartNew();
                while (sw.ElapsedMilliseconds < 60000)
                {
                    if (proc.HasExited)
                    {
                        try
                        {
                            Directory.CreateDirectory(Path.Combine(dataDir, "logs"));
                            File.WriteAllText(Path.Combine(dataDir, "logs", "self-test-stderr.log"), stderrBuf.ToString());
                        }
                        catch { }
                        return 3;
                    }
                    try
                    {
                        var req = (HttpWebRequest)WebRequest.Create(healthUrl);
                        req.Timeout = 2500;
                        using (var resp = (HttpWebResponse)req.GetResponse())
                        {
                            if ((int)resp.StatusCode == 200)
                            {
                                responded = true;
                                break;
                            }
                        }
                    }
                    catch (WebException wex)
                    {
                        var resp = wex.Response as HttpWebResponse;
                        // In a clean environment without PostgreSQL, 503 JSON from /healthz/ still proves WSGI + Django + 503 guard work.
                        if (resp != null && (int)resp.StatusCode == 503)
                        {
                            responded = true;
                            break;
                        }
                    }
                    catch { }
                    Thread.Sleep(400);
                }

                if (!responded)
                {
                    try
                    {
                        Directory.CreateDirectory(Path.Combine(dataDir, "logs"));
                        File.WriteAllText(Path.Combine(dataDir, "logs", "self-test-stderr.log"), stderrBuf.ToString());
                    }
                    catch { }
                    return 4;
                }

                // Verify root page responds cleanly (200 or 503 recovery page, never 500).
                try
                {
                    var rootReq = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/", port));
                    rootReq.Timeout = 3000;
                    using (var rootResp = (HttpWebResponse)rootReq.GetResponse())
                    {
                        if ((int)rootResp.StatusCode != 200) { return 5; }
                    }
                }
                catch (WebException wex)
                {
                    var resp = wex.Response as HttpWebResponse;
                    if (resp == null || (int)resp.StatusCode != 503) { return 5; }
                }

                // Graceful shutdown via loopback control token.
                try
                {
                    var stopReq = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/__visionline_shutdown", port));
                    stopReq.Method = "POST";
                    stopReq.Timeout = 3000;
                    stopReq.Headers["X-VisionLine-Control-Token"] = token;
                    stopReq.ContentLength = 0;
                    using (var stopResp = (HttpWebResponse)stopReq.GetResponse()) { }
                }
                catch { }

                if (!proc.WaitForExit(8000))
                {
                    proc.Kill();
                    return 6;
                }
                return 0;
            }
            finally
            {
                if (proc != null && !proc.HasExited)
                {
                    try { proc.Kill(); } catch { }
                }
            }
        }

        public static int FindFreePort(int preferred)
        {
            for (int p = preferred; p < preferred + 40; p++)
            {
                try
                {
                    var listener = new TcpListener(IPAddress.Loopback, p);
                    listener.Start();
                    listener.Stop();
                    return p;
                }
                catch { }
            }
            var fallback = new TcpListener(IPAddress.Loopback, 0);
            fallback.Start();
            int assigned = ((IPEndPoint)fallback.LocalEndpoint).Port;
            fallback.Stop();
            return assigned;
        }

        public static string GenerateRandomToken()
        {
            byte[] buf = new byte[24];
            using (var rng = RandomNumberGenerator.Create())
            {
                rng.GetBytes(buf);
            }
            return Convert.ToBase64String(buf).Replace("+", "-").Replace("/", "_").TrimEnd('=');
        }
    }

    internal sealed class VisionLineWindow : Form
    {
        private readonly string _userDataFolder;
        private WebView2 _webView;
        private Panel _overlay;
        private Label _statusLabel;
        private Label _detailLabel;
        private Button _fallbackBrowserBtn;
        private Button _retryBtn;
        private string _targetUrl = "";
        private bool _webViewReady;
        private bool _allowClose;

        public event Action OpenInBrowserRequested;
        public event Action RetryRequested;

        public VisionLineWindow(string userDataFolder)
        {
            _userDataFolder = userDataFolder;
            Text = "VisionLine Edge QA";
            Width = 1280;
            Height = 840;
            MinimumSize = new Size(880, 620);
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Dpi;
            Icon = SystemIcons.Application;

            bool dark = NativeTheme.IsWindowsDarkMode();
            BackColor = dark ? Color.FromArgb(13, 21, 25) : Color.FromArgb(243, 246, 247);

            _overlay = new Panel
            {
                Dock = DockStyle.Fill,
                BackColor = BackColor
            };

            _statusLabel = new Label
            {
                Text = "Starting VisionLine Edge QA...",
                Font = new Font("Segoe UI", 14f, FontStyle.Bold),
                ForeColor = dark ? Color.FromArgb(236, 244, 247) : Color.FromArgb(17, 29, 34),
                AutoSize = true
            };
            _detailLabel = new Label
            {
                Text = "Checking local PostgreSQL cluster, vision model, and station service.",
                Font = new Font("Segoe UI", 9.5f, FontStyle.Regular),
                ForeColor = dark ? Color.FromArgb(178, 197, 206) : Color.FromArgb(74, 93, 102),
                AutoSize = true
            };
            _retryBtn = new Button
            {
                Text = "Retry Connection",
                Width = 150,
                Height = 36,
                Visible = false
            };
            _retryBtn.Click += delegate
            {
                if (RetryRequested != null) { RetryRequested(); }
            };
            _fallbackBrowserBtn = new Button
            {
                Text = "Open in External Browser",
                Width = 190,
                Height = 36,
                Visible = false
            };
            _fallbackBrowserBtn.Click += delegate
            {
                if (OpenInBrowserRequested != null) { OpenInBrowserRequested(); }
            };

            _overlay.Controls.Add(_statusLabel);
            _overlay.Controls.Add(_detailLabel);
            _overlay.Controls.Add(_retryBtn);
            _overlay.Controls.Add(_fallbackBrowserBtn);
            _overlay.Resize += delegate { LayoutOverlay(); };

            Controls.Add(_overlay);
            HandleCreated += delegate { NativeTheme.ApplyWindowChrome(Handle, NativeTheme.IsWindowsDarkMode(), false); };
            Shown += delegate
            {
                NativeTheme.ApplyWindowChrome(Handle, NativeTheme.IsWindowsDarkMode(), false);
                LayoutOverlay();
            };
            FormClosing += delegate(object s, FormClosingEventArgs e)
            {
                if (!_allowClose && e.CloseReason == CloseReason.UserClosing)
                {
                    e.Cancel = true;
                    Hide();
                }
            };
        }

        private void LayoutOverlay()
        {
            int cx = Math.Max(40, (_overlay.ClientSize.Width - Math.Max(_statusLabel.Width, _detailLabel.Width)) / 2);
            int cy = Math.Max(40, (_overlay.ClientSize.Height / 2) - 48);
            _statusLabel.Location = new Point(cx, cy);
            _detailLabel.Location = new Point(cx, cy + 36);
            _retryBtn.Location = new Point(cx, cy + 76);
            _fallbackBrowserBtn.Location = new Point(cx + 162, cy + 76);
        }

        public void ShowStatus(string heading, string detail, bool showActions)
        {
            if (InvokeRequired)
            {
                BeginInvoke((Action)delegate { ShowStatus(heading, detail, showActions); });
                return;
            }
            _statusLabel.Text = heading;
            _detailLabel.Text = detail;
            _retryBtn.Visible = showActions;
            _fallbackBrowserBtn.Visible = showActions;
            _overlay.Visible = true;
            _overlay.BringToFront();
            LayoutOverlay();
        }

        public async void NavigateToUrl(string url)
        {
            if (InvokeRequired)
            {
                BeginInvoke((Action)delegate { NavigateToUrl(url); });
                return;
            }
            _targetUrl = url;
            if (_webView == null)
            {
                try
                {
                    _webView = new WebView2 { Dock = DockStyle.Fill };
                    Controls.Add(_webView);
                    _overlay.BringToFront();

                    Directory.CreateDirectory(_userDataFolder);
                    var env = await CoreWebView2Environment.CreateAsync(null, _userDataFolder);
                    await _webView.EnsureCoreWebView2Async(env);

                    _webView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
                    _webView.CoreWebView2.Settings.IsStatusBarEnabled = false;
                    _webView.CoreWebView2.NavigationCompleted += delegate(object s, CoreWebView2NavigationCompletedEventArgs args)
                    {
                        if (args.IsSuccess)
                        {
                            _overlay.Visible = false;
                        }
                        else
                        {
                            ShowStatus(
                                "Station connection interrupted",
                                "VisionLine could not reach the local station server. Click Retry or inspect diagnostics from the tray icon.",
                                true
                            );
                        }
                    };
                    _webViewReady = true;
                }
                catch (Exception ex)
                {
                    ShowStatus(
                        "WebView2 runtime unavailable",
                        "Embedded desktop view requires Microsoft Edge WebView2 (" + ex.Message + "). You can open VisionLine in your external browser.",
                        true
                    );
                    return;
                }
            }

            if (_webViewReady && !string.IsNullOrEmpty(_targetUrl))
            {
                _webView.CoreWebView2.Navigate(_targetUrl);
            }
        }

        public void AllowRealClose()
        {
            _allowClose = true;
        }
    }

    internal sealed class VisionLineAppContext : ApplicationContext
    {
        private readonly string _portableRoot;
        private readonly string _pythonExe;
        private readonly string _serverScript;
        private readonly string _dataDir;
        private readonly NotifyIcon _tray;
        private readonly ModernTrayMenu _trayMenu;
        private readonly VisionLineWindow _mainWindow;
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer();
        private readonly EventWaitHandle _activateEvent;
        private readonly Thread _activateThread;

        private Process _serverProc;
        private Process _tunnelProc;
        private int _port;
        private string _controlToken = "";
        private string _activeRemoteUrl = "";
        private string _activeRemoteCredential = "";
        private volatile bool _exiting;

        public VisionLineAppContext(string portableRoot, string pythonExe, string serverScript, string dataDir)
        {
            _portableRoot = portableRoot;
            _pythonExe = pythonExe;
            _serverScript = serverScript;
            _dataDir = dataDir;

            _mainWindow = new VisionLineWindow(Path.Combine(_dataDir, "webview2-profile"));
            _mainWindow.OpenInBrowserRequested += delegate { OpenInExternalBrowser(); };
            _mainWindow.RetryRequested += delegate { StartServerAndConnect(false); };

            LauncherUiPrefs.Load(_dataDir);
            _trayMenu = new ModernTrayMenu(BuildMenuEntries());
            _trayMenu.ApplyThemeOverride(LauncherUiPrefs.ThemeOverride());

            _tray = new NotifyIcon
            {
                Icon = AppIconLoader.Load(),
                Text = LauncherUiPrefs.T("VisionLine Edge QA (Portable)", "VisionLine Edge QA (Portátil)"),
                Visible = true
            };
            _tray.MouseUp += delegate(object sender, MouseEventArgs e)
            {
                if (e.Button == MouseButtons.Right)
                {
                    if (_trayMenu.Visible || _trayMenu.WasRecentlyDismissed())
                    {
                        _trayMenu.Hide();
                    }
                    else
                    {
                        LauncherUiPrefs.Load(_dataDir);
                        _trayMenu.SetEntries(BuildMenuEntries());
                        _trayMenu.ApplyThemeOverride(LauncherUiPrefs.ThemeOverride());
                        _tray.Text = LauncherUiPrefs.T("VisionLine Edge QA (Portable)", "VisionLine Edge QA (Portátil)");
                        _trayMenu.ShowAt(Cursor.Position);
                    }
                }
                else if (e.Button == MouseButtons.Left)
                {
                    ShowMainWindow();
                }
            };
            _tray.DoubleClick += delegate { ShowMainWindow(); };

            _activateEvent = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\VisionLineEdgeQA_Portable_Activate_v1");
            _activateThread = new Thread(ListenForActivation) { IsBackground = true };
            _activateThread.Start();

            ShowMainWindow();
            StartServerAndConnect(true);
        }

        private List<ModernMenuEntry> BuildMenuEntries()
        {
            return new List<ModernMenuEntry>
            {
                ModernMenuEntry.Action(LauncherUiPrefs.T("Open VisionLine Window", "Abrir ventana de VisionLine"), "\uE8A7", delegate { ShowMainWindow(); }, true, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Station & Cluster Status...", "Estado de estación y clúster..."), "\uE9D2", delegate { ShowHealthDialog(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("PostgreSQL Cluster & Profiles...", "Clúster y perfiles PostgreSQL..."), "\uE968", delegate { OpenClusterProfilesDialog(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Remote Access (Cloudflare)...", "Acceso remoto (Cloudflare)..."), "\uE774", delegate { OpenRemoteAccessDialog(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Language & Theme...", "Idioma y tema..."), "\uE775", delegate { OpenPreferencesDialog(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("System Diagnostics...", "Diagnóstico del sistema..."), "\uE9D9", delegate { ShowDiagnosticsDialog(); }, false, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Open Data Folder", "Abrir carpeta de datos"), "\uE8B7", delegate { Process.Start("explorer.exe", _dataDir); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Open Server Logs", "Abrir registros del servidor"), "\uE8A5", delegate { OpenLogsFolder(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Open in External Browser", "Abrir en navegador externo"), "\uE774", delegate { OpenInExternalBrowser(); }, false, false),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Restart VisionLine Service", "Reiniciar servicio VisionLine"), "\uE72C", delegate { StartServerAndConnect(false); }, false, false),
                ModernMenuEntry.Separator(),
                ModernMenuEntry.Action(LauncherUiPrefs.T("Stop VisionLine and Exit", "Detener VisionLine y salir"), "\uE7E8", delegate { ExitCleanly(); }, false, true)
            };
        }

        private void OpenPreferencesDialog()
        {
            LauncherUiPrefs.Load(_dataDir);
            using (var dlg = new PreferencesDialog(LauncherUiPrefs.Language, LauncherUiPrefs.Theme))
            {
                if (dlg.ShowDialog() != DialogResult.OK) { return; }
                LauncherUiPrefs.Language = dlg.SelectedLanguage;
                LauncherUiPrefs.Theme = dlg.SelectedTheme;
                LauncherUiPrefs.Save(_dataDir);
                _trayMenu.SetEntries(BuildMenuEntries());
                _trayMenu.ApplyThemeOverride(LauncherUiPrefs.ThemeOverride());
                _tray.Text = LauncherUiPrefs.T("VisionLine Edge QA (Portable)", "VisionLine Edge QA (Portátil)");
            }
        }

        private void ListenForActivation()
        {
            while (!_exiting)
            {
                if (_activateEvent.WaitOne(500) && !_exiting)
                {
                    try { _mainWindow.BeginInvoke((Action)ShowMainWindow); } catch { }
                }
            }
        }

        private void ShowMainWindow()
        {
            if (_mainWindow.IsDisposed) { return; }
            if (!_mainWindow.Visible) { _mainWindow.Show(); }
            if (_mainWindow.WindowState == FormWindowState.Minimized)
            {
                _mainWindow.WindowState = FormWindowState.Normal;
            }
            _mainWindow.Activate();
            _mainWindow.BringToFront();
        }

        private void OpenInExternalBrowser()
        {
            if (_port > 0)
            {
                Process.Start(string.Format("http://127.0.0.1:{0}/", _port));
            }
        }

        private void OpenLogsFolder()
        {
            string logsDir = Path.Combine(_dataDir, "logs");
            Directory.CreateDirectory(logsDir);
            Process.Start("explorer.exe", logsDir);
        }

        private string RunBridgeCommand(string arguments, string stdinJson, out int exitCode)
        {
            var psi = new ProcessStartInfo(_pythonExe)
            {
                Arguments = string.Format("\"{0}\" --data-dir \"{1}\" {2}", _serverScript, _dataDir, arguments),
                WorkingDirectory = Path.GetDirectoryName(_serverScript),
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                RedirectStandardInput = stdinJson != null
            };
            using (var proc = Process.Start(psi))
            {
                if (stdinJson != null)
                {
                    proc.StandardInput.Write(stdinJson);
                    proc.StandardInput.Close();
                }
                string output = proc.StandardOutput.ReadToEnd();
                proc.WaitForExit(35000);
                exitCode = proc.ExitCode;
                return output.Trim();
            }
        }

        private void StartServerAndConnect(bool firstRunCheck)
        {
            _mainWindow.ShowStatus(
                "Starting VisionLine Edge QA...",
                "Checking local PostgreSQL cluster, vision model, and station service.",
                false
            );

            ThreadPool.QueueUserWorkItem(delegate
            {
                StopServer();
                _port = Program.FindFreePort(8000);
                _controlToken = Program.GenerateRandomToken();

                var psi = new ProcessStartInfo(_pythonExe)
                {
                    Arguments = string.Format("\"{0}\" --data-dir \"{1}\" --port {2} --control-token \"{3}\"", _serverScript, _dataDir, _port, _controlToken),
                    WorkingDirectory = Path.GetDirectoryName(_serverScript),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                _serverProc = Process.Start(psi);
                _serverProc.BeginOutputReadLine();
                _serverProc.BeginErrorReadLine();

                string healthUrl = string.Format("http://127.0.0.1:{0}/healthz/", _port);
                bool serverUp = false;
                bool clusterOk = false;
                var sw = Stopwatch.StartNew();

                while (sw.ElapsedMilliseconds < 35000)
                {
                    if (_serverProc == null || _serverProc.HasExited) { break; }
                    try
                    {
                        var req = (HttpWebRequest)WebRequest.Create(healthUrl);
                        req.Timeout = 2500;
                        using (var resp = (HttpWebResponse)req.GetResponse())
                        {
                            serverUp = true;
                            clusterOk = ((int)resp.StatusCode == 200);
                            break;
                        }
                    }
                    catch (WebException wex)
                    {
                        var resp = wex.Response as HttpWebResponse;
                        if (resp != null && (int)resp.StatusCode == 503)
                        {
                            serverUp = true;
                            clusterOk = false;
                            break;
                        }
                    }
                    catch { }
                    Thread.Sleep(400);
                }

                _mainWindow.BeginInvoke((Action)delegate
                {
                    if (!serverUp)
                    {
                        _mainWindow.ShowStatus(
                            "VisionLine service failed to start",
                            "Review server logs in your data folder or click Retry.",
                            true
                        );
                        return;
                    }
                    if (!clusterOk && firstRunCheck)
                    {
                        _mainWindow.ShowStatus(
                            "PostgreSQL cluster setup required",
                            "Configure or auto-provision a local PostgreSQL cluster to continue.",
                            true
                        );
                        OpenClusterProfilesDialog();
                        return;
                    }
                    _mainWindow.NavigateToUrl(string.Format("http://127.0.0.1:{0}/", _port));
                });
            });
        }

        private void StopServer()
        {
            if (_serverProc == null) { return; }
            try
            {
                if (!_serverProc.HasExited && _port > 0 && !string.IsNullOrEmpty(_controlToken))
                {
                    var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/__visionline_shutdown", _port));
                    req.Method = "POST";
                    req.Timeout = 2000;
                    req.Headers["X-VisionLine-Control-Token"] = _controlToken;
                    req.ContentLength = 0;
                    using (var resp = (HttpWebResponse)req.GetResponse()) { }
                }
            }
            catch { }
            try
            {
                if (!_serverProc.WaitForExit(4000))
                {
                    _serverProc.Kill();
                }
            }
            catch { }
            _serverProc = null;
        }

        private void ShowHealthDialog()
        {
            string summary = "Server is not running.";
            if (_port > 0)
            {
                try
                {
                    var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/healthz/", _port));
                    req.Timeout = 3000;
                    using (var resp = (HttpWebResponse)req.GetResponse())
                    using (var reader = new StreamReader(resp.GetResponseStream()))
                    {
                        summary = FormatHealthJson(reader.ReadToEnd());
                    }
                }
                catch (WebException wex)
                {
                    var resp = wex.Response as HttpWebResponse;
                    if (resp != null)
                    {
                        using (var reader = new StreamReader(resp.GetResponseStream()))
                        {
                            summary = FormatHealthJson(reader.ReadToEnd());
                        }
                    }
                    else
                    {
                        summary = "Could not reach local VisionLine health endpoint.";
                    }
                }
            }
            MessageBox.Show(summary, "VisionLine Station & Cluster Status", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private string FormatHealthJson(string jsonText)
        {
            try
            {
                var doc = _json.Deserialize<Dictionary<string, object>>(jsonText);
                var layers = doc["layers"] as Dictionary<string, object>;
                var details = doc["details"] as Dictionary<string, object>;
                var sb = new StringBuilder();
                sb.AppendLine("Overall Status: " + doc["status"]);
                sb.AppendLine("Process Started: " + layers["process_started"]);
                sb.AppendLine("PostgreSQL Reachable: " + layers["database_reachable"] + " (" + details["database_version"] + ", " + details["database_latency_ms"] + " ms)");
                sb.AppendLine("Schema Ready: " + layers["schema_ready"]);
                sb.AppendLine("Vision Assets Ready: " + layers["vision_assets_ready"] + " (" + details["replay_images"] + " images)");
                sb.AppendLine("Cluster Operational: " + layers["cluster_operational"]);
                if (!string.IsNullOrEmpty(_activeRemoteUrl))
                {
                    sb.AppendLine("Remote Access: ACTIVE (" + _activeRemoteUrl + ")");
                }
                else
                {
                    sb.AppendLine("Remote Access: Disabled (loopback only)");
                }
                return sb.ToString();
            }
            catch
            {
                return jsonText;
            }
        }

        private void ShowDiagnosticsDialog()
        {
            int code;
            string raw = RunBridgeCommand("--diagnostics-json", null, out code);
            MessageBox.Show(
                string.IsNullOrEmpty(raw) ? "Diagnostics unavailable." : raw,
                "VisionLine System Diagnostics",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information
            );
        }

        private void OpenClusterProfilesDialog()
        {
            using (var form = new ClusterProfilesForm(this))
            {
                if (form.ShowDialog(_mainWindow) == DialogResult.OK)
                {
                    StartServerAndConnect(false);
                }
            }
        }

        private void OpenRemoteAccessDialog()
        {
            using (var form = new RemoteAccessForm(this))
            {
                form.ShowDialog(_mainWindow);
            }
        }

        internal string InvokeBridge(string args, string stdinJson, out int code)
        {
            return RunBridgeCommand(args, stdinJson, out code);
        }

        internal string ActiveRemoteUrl { get { return _activeRemoteUrl; } }
        internal string ActiveRemoteCredential { get { return _activeRemoteCredential; } }

        internal bool StartQuickTunnel(out string urlOut, out string credentialOut, out string errorOut)
        {
            urlOut = "";
            credentialOut = "";
            errorOut = "";

            int code;
            string cfJson = RunBridgeCommand("--discover-cloudflared", null, out code);
            var cf = _json.Deserialize<Dictionary<string, object>>(cfJson);
            string cfExe = cf.ContainsKey("path") ? Convert.ToString(cf["path"]) : "";
            bool cfSigned = cf.ContainsKey("signed") && Convert.ToBoolean(cf["signed"]);

            if (string.IsNullOrEmpty(cfExe) || !File.Exists(cfExe))
            {
                errorOut = "cloudflared.exe was not found. Place signed cloudflared.exe in the portable tools\\ folder or install Cloudflare Tunnel.";
                return false;
            }
            if (!cfSigned)
            {
                errorOut = "Refused to launch cloudflared.exe because its Windows Authenticode signature could not be verified as Cloudflare.";
                return false;
            }

            string credJson = RunBridgeCommand("--remote-rotate-credential", null, out code);
            var cred = _json.Deserialize<Dictionary<string, object>>(credJson);
            string plaintextCred = Convert.ToString(cred["credential"]);

            StopTunnel();

            string foundUrl = "";
            bool tunnelRegistered = false;
            bool rateLimited429 = false;
            var tunnelReady = new ManualResetEventSlim(false);
            var regex = new Regex(@"https://[a-z0-9-]+\.trycloudflare\.com", RegexOptions.IgnoreCase);

            var psi = new ProcessStartInfo(cfExe)
            {
                Arguments = string.Format("tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:{0}", _port),
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardError = true
            };
            _tunnelProc = Process.Start(psi);
            _tunnelProc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (e.Data == null) { return; }
                if (e.Data.IndexOf("status 429", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    rateLimited429 = true;
                    tunnelReady.Set();
                    return;
                }
                if (string.IsNullOrEmpty(foundUrl))
                {
                    var m = regex.Match(e.Data);
                    if (m.Success) { foundUrl = m.Value; }
                }
                if (!tunnelRegistered && e.Data.IndexOf("Registered tunnel connection", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    tunnelRegistered = true;
                }
                if (!string.IsNullOrEmpty(foundUrl) && tunnelRegistered)
                {
                    tunnelReady.Set();
                }
            };
            _tunnelProc.BeginErrorReadLine();

            if (!tunnelReady.Wait(22000) || rateLimited429 || string.IsNullOrEmpty(foundUrl))
            {
                StopTunnel();
                errorOut = rateLimited429
                    ? "Cloudflare Quick Tunnel rate-limited this IP (HTTP 429). Wait a few minutes or configure a Named Tunnel."
                    : "Could not establish Cloudflare Quick Tunnel. Verify Internet connectivity and retry.";
                return false;
            }

            string host = new Uri(foundUrl).Host;
            var credRecord = new Dictionary<string, object>
            {
                { "hash_hex", cred["hash_hex"] },
                { "salt_hex", cred["salt_hex"] },
                { "created_at", cred["created_at"] }
            };
            if (!PushRemoteConfigToServer(true, host, credRecord))
            {
                StopTunnel();
                errorOut = "Failed to register remote hostname with local VisionLine server.";
                return false;
            }

            if (!WaitForPublicTunnelReady(foundUrl, 30000))
            {
                StopTunnel();
                errorOut = "Cloudflare tunnel started, but the public HTTPS URL did not respond within 30 seconds.";
                return false;
            }

            _activeRemoteUrl = foundUrl;
            _activeRemoteCredential = plaintextCred;
            urlOut = foundUrl;
            credentialOut = plaintextCred;
            return true;
        }

        private bool PushRemoteConfigToServer(bool enabled, string host, Dictionary<string, object> credRecord)
        {
            if (_port <= 0 || string.IsNullOrEmpty(_controlToken)) { return false; }
            try
            {
                var payload = new Dictionary<string, object>
                {
                    { "enabled", enabled },
                    { "host", host ?? "" },
                    { "credential_record", credRecord }
                };
                byte[] bytes = Encoding.UTF8.GetBytes(_json.Serialize(payload));
                var req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/__visionline_remote", _port));
                req.Method = "POST";
                req.ContentType = "application/json";
                req.Timeout = 3000;
                req.Headers["X-VisionLine-Control-Token"] = _controlToken;
                req.ContentLength = bytes.Length;
                using (var stream = req.GetRequestStream())
                {
                    stream.Write(bytes, 0, bytes.Length);
                }
                using (var resp = (HttpWebResponse)req.GetResponse())
                {
                    return (int)resp.StatusCode == 200;
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool WaitForPublicTunnelReady(string url, int timeoutMs)
        {
            var sw = Stopwatch.StartNew();
            // Brief wait before first lookup prevents Windows from caching NXDOMAIN for 60 seconds.
            Thread.Sleep(6000);
            string probe = url.TrimEnd('/') + "/healthz/";
            while (sw.ElapsedMilliseconds < timeoutMs)
            {
                try
                {
                    var req = (HttpWebRequest)WebRequest.Create(probe);
                    req.Timeout = 4000;
                    req.AllowAutoRedirect = false;
                    using (var resp = (HttpWebResponse)req.GetResponse())
                    {
                        if ((int)resp.StatusCode < 500) { return true; }
                    }
                }
                catch (WebException wex)
                {
                    var resp = wex.Response as HttpWebResponse;
                    if (resp != null && (int)resp.StatusCode < 500) { return true; }
                }
                catch { }
                Thread.Sleep(2000);
            }
            return false;
        }

        internal void StopTunnel()
        {
            _activeRemoteUrl = "";
            _activeRemoteCredential = "";
            PushRemoteConfigToServer(false, "", null);
            if (_tunnelProc != null)
            {
                try
                {
                    if (!_tunnelProc.HasExited)
                    {
                        _tunnelProc.Kill();
                        _tunnelProc.WaitForExit(3000);
                    }
                }
                catch { }
                _tunnelProc = null;
            }
        }

        private void ExitCleanly()
        {
            _exiting = true;
            if (_trayMenu != null)
            {
                _trayMenu.Hide();
                _trayMenu.Dispose();
            }
            StopTunnel();
            StopServer();
            try
            {
                int code;
                RunBridgeCommand("--stop-managed-postgres", null, out code);
            }
            catch { }
            try
            {
                _mainWindow.AllowRealClose();
                _mainWindow.Close();
                _mainWindow.Dispose();
            }
            catch { }
            _tray.Visible = false;
            _tray.Dispose();
            ExitThread();
        }
    }

    internal sealed class ClusterProfilesForm : Form
    {
        private readonly VisionLineAppContext _ctx;
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer();
        private readonly TextBox _hostBox = new TextBox { Text = "127.0.0.1" };
        private readonly TextBox _portBox = new TextBox { Text = "5432" };
        private readonly TextBox _dbBox = new TextBox { Text = "visionline" };
        private readonly TextBox _userBox = new TextBox { Text = "visionline" };
        private readonly TextBox _passBox = new TextBox { UseSystemPasswordChar = true };
        private readonly Label _statusLabel = new Label { AutoSize = true };

        public ClusterProfilesForm(VisionLineAppContext ctx)
        {
            _ctx = ctx;
            Text = "PostgreSQL Cluster & Profiles";
            Width = 520;
            Height = 420;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterParent;
            AutoScaleMode = AutoScaleMode.Dpi;
            Padding = new Padding(16);

            var layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                ColumnCount = 2,
                RowCount = 9,
                AutoSize = true
            };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 130));
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

            var autoBtn = new Button { Text = "Auto-Provision Managed Local Cluster", Width = 290, Height = 36 };
            autoBtn.Click += delegate
            {
                _statusLabel.Text = "Provisioning local PostgreSQL cluster...";
                Application.DoEvents();
                int code;
                string res = _ctx.InvokeBridge("--ensure-managed-postgres", null, out code);
                var parsed = _json.Deserialize<Dictionary<string, object>>(res);
                if (parsed.ContainsKey("ok") && Convert.ToBoolean(parsed["ok"]))
                {
                    DialogResult = DialogResult.OK;
                    Close();
                }
                else
                {
                    _statusLabel.Text = Convert.ToString(parsed["error"]);
                }
            };
            layout.Controls.Add(autoBtn, 0, 0);
            layout.SetColumnSpan(autoBtn, 2);

            AddRow(layout, 1, "Host:", _hostBox);
            AddRow(layout, 2, "Port:", _portBox);
            AddRow(layout, 3, "Database:", _dbBox);
            AddRow(layout, 4, "Username:", _userBox);
            AddRow(layout, 5, "Password:", _passBox);

            var btnRow = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true };
            var testBtn = new Button { Text = "Test Connection", Width = 135, Height = 34 };
            testBtn.Click += delegate
            {
                int code;
                string res = _ctx.InvokeBridge("--test-profile-json", SerializeForm(), out code);
                var parsed = _json.Deserialize<Dictionary<string, object>>(res);
                _statusLabel.Text = Convert.ToString(parsed["message"]);
            };
            var saveBtn = new Button { Text = "Save & Connect", Width = 135, Height = 34 };
            saveBtn.Click += delegate
            {
                int code;
                string testRes = _ctx.InvokeBridge("--test-profile-json", SerializeForm(), out code);
                var parsed = _json.Deserialize<Dictionary<string, object>>(testRes);
                if (!parsed.ContainsKey("ok") || !Convert.ToBoolean(parsed["ok"]))
                {
                    _statusLabel.Text = Convert.ToString(parsed["message"]);
                    return;
                }
                _ctx.InvokeBridge("--save-profile-json", SerializeForm(), out code);
                DialogResult = DialogResult.OK;
                Close();
            };
            var closeBtn = new Button { Text = "Close", Width = 90, Height = 34 };
            closeBtn.Click += delegate { Close(); };
            btnRow.Controls.Add(testBtn);
            btnRow.Controls.Add(saveBtn);
            btnRow.Controls.Add(closeBtn);
            layout.Controls.Add(btnRow, 0, 6);
            layout.SetColumnSpan(btnRow, 2);

            _statusLabel.MaximumSize = new Size(460, 0);
            layout.Controls.Add(_statusLabel, 0, 7);
            layout.SetColumnSpan(_statusLabel, 2);

            Controls.Add(layout);
        }

        private string SerializeForm()
        {
            var payload = new Dictionary<string, object>
            {
                { "host", _hostBox.Text.Trim() },
                { "port", _portBox.Text.Trim() },
                { "dbname", _dbBox.Text.Trim() },
                { "user", _userBox.Text.Trim() },
                { "password", _passBox.Text }
            };
            return _json.Serialize(payload);
        }

        private static void AddRow(TableLayoutPanel panel, int row, string label, Control control)
        {
            control.Dock = DockStyle.Fill;
            panel.Controls.Add(new Label { Text = label, AutoSize = true, Anchor = AnchorStyles.Left }, 0, row);
            panel.Controls.Add(control, 1, row);
        }
    }

    internal sealed class RemoteAccessForm : Form
    {
        private readonly VisionLineAppContext _ctx;
        private readonly TextBox _urlBox = new TextBox { ReadOnly = true, Dock = DockStyle.Fill };
        private readonly TextBox _credBox = new TextBox { ReadOnly = true, Dock = DockStyle.Fill };
        private readonly Label _statusLabel = new Label { AutoSize = true };

        public RemoteAccessForm(VisionLineAppContext ctx)
        {
            _ctx = ctx;
            Text = "Remote Access (Cloudflare Quick Tunnel)";
            Width = 560;
            Height = 360;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterParent;
            AutoScaleMode = AutoScaleMode.Dpi;
            Padding = new Padding(16);

            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 6 };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 140));
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

            var intro = new Label
            {
                Text = "Expose only the local VisionLine HTTP interface via an opt-in Cloudflare Quick Tunnel protected by a 256-bit VisionLine access credential. PostgreSQL is never exposed.",
                AutoSize = true,
                MaximumSize = new Size(500, 0)
            };
            layout.Controls.Add(intro, 0, 0);
            layout.SetColumnSpan(intro, 2);

            layout.Controls.Add(new Label { Text = "Public HTTPS URL:", AutoSize = true, Anchor = AnchorStyles.Left }, 0, 1);
            layout.Controls.Add(_urlBox, 1, 1);
            layout.Controls.Add(new Label { Text = "256-bit Credential:", AutoSize = true, Anchor = AnchorStyles.Left }, 0, 2);
            layout.Controls.Add(_credBox, 1, 2);

            var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true };
            var startBtn = new Button { Text = "Start Quick Tunnel", Width = 145, Height = 36 };
            var copyUrlBtn = new Button { Text = "Copy URL", Width = 95, Height = 36 };
            var copyCredBtn = new Button { Text = "Copy Key", Width = 95, Height = 36 };
            var stopBtn = new Button { Text = "Stop & Revoke", Width = 125, Height = 36 };

            startBtn.Click += delegate
            {
                startBtn.Enabled = false;
                _statusLabel.Text = "Starting cloudflared (HTTP/2), awaiting tunnel registration and live HTTPS probe...";
                Application.DoEvents();
                string url, cred, err;
                if (_ctx.StartQuickTunnel(out url, out cred, out err))
                {
                    _urlBox.Text = url;
                    _credBox.Text = cred;
                    _statusLabel.Text = "Remote access verified and ready over HTTPS.";
                }
                else
                {
                    _statusLabel.Text = err;
                }
                startBtn.Enabled = true;
            };
            copyUrlBtn.Click += delegate
            {
                if (!string.IsNullOrEmpty(_urlBox.Text)) { Clipboard.SetText(_urlBox.Text); }
            };
            copyCredBtn.Click += delegate
            {
                if (!string.IsNullOrEmpty(_credBox.Text)) { Clipboard.SetText(_credBox.Text); }
            };
            stopBtn.Click += delegate
            {
                _ctx.StopTunnel();
                int code;
                _ctx.InvokeBridge("--remote-revoke-credential", null, out code);
                _urlBox.Text = "";
                _credBox.Text = "";
                _statusLabel.Text = "Remote tunnel stopped and credential revoked.";
            };

            actions.Controls.Add(startBtn);
            actions.Controls.Add(copyUrlBtn);
            actions.Controls.Add(copyCredBtn);
            actions.Controls.Add(stopBtn);
            layout.Controls.Add(actions, 0, 3);
            layout.SetColumnSpan(actions, 2);

            _statusLabel.MaximumSize = new Size(500, 0);
            _urlBox.Text = _ctx.ActiveRemoteUrl;
            _credBox.Text = _ctx.ActiveRemoteCredential;
            _statusLabel.Text = string.IsNullOrEmpty(_ctx.ActiveRemoteUrl)
                ? "Remote access is currently disabled (loopback only)."
                : "Remote access is active.";
            layout.Controls.Add(_statusLabel, 0, 4);
            layout.SetColumnSpan(_statusLabel, 2);

            Controls.Add(layout);
        }
    }

    internal sealed class ModernMenuEntry
    {
        public bool IsSeparator;
        public string Text;
        public string Glyph;
        public Action Handler;
        public bool IsPrimary;
        public bool IsDestructive;

        public static ModernMenuEntry Separator()
        {
            return new ModernMenuEntry { IsSeparator = true };
        }

        public static ModernMenuEntry Action(string text, string glyph, Action handler, bool primary, bool destructive)
        {
            return new ModernMenuEntry
            {
                IsSeparator = false,
                Text = text,
                Glyph = glyph,
                Handler = handler,
                IsPrimary = primary,
                IsDestructive = destructive
            };
        }
    }

    internal sealed class ModernTrayMenu : Form
    {
        private const int CS_DROPSHADOW = 0x00020000;
        private readonly List<ModernMenuEntry> _entries;
        private readonly List<Rectangle> _itemBounds = new List<Rectangle>();
        private int _hoverIndex = -1;
        private bool? _themeOverride;
        private DateTime _lastDismissUtc = DateTime.MinValue;

        private const int MenuWidth = 286;
        private const int PaddingX = 8;
        private const int PaddingY = 8;
        private const int ItemHeight = 36;
        private const int SeparatorHeight = 11;

        public ModernTrayMenu(List<ModernMenuEntry> entries)
        {
            _entries = entries;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            DoubleBuffered = true;
            KeyPreview = true;
            StartPosition = FormStartPosition.Manual;

            RecalculateLayout();

            Deactivate += delegate
            {
                _lastDismissUtc = DateTime.UtcNow;
                Hide();
            };
            KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Escape)
                {
                    _lastDismissUtc = DateTime.UtcNow;
                    Hide();
                    e.Handled = true;
                }
            };
            MouseMove += delegate(object s, MouseEventArgs e)
            {
                int idx = HitTest(e.Location);
                if (idx != _hoverIndex)
                {
                    _hoverIndex = idx;
                    Invalidate();
                }
            };
            MouseLeave += delegate
            {
                if (_hoverIndex != -1)
                {
                    _hoverIndex = -1;
                    Invalidate();
                }
            };
            MouseUp += delegate(object s, MouseEventArgs e)
            {
                if (e.Button != MouseButtons.Left) { return; }
                int idx = HitTest(e.Location);
                if (idx >= 0 && idx < _entries.Count && !_entries[idx].IsSeparator)
                {
                    Action handler = _entries[idx].Handler;
                    Hide();
                    if (handler != null) { handler(); }
                }
            };
        }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ClassStyle |= CS_DROPSHADOW;
                return cp;
            }
        }

        public bool WasRecentlyDismissed()
        {
            return (DateTime.UtcNow - _lastDismissUtc).TotalMilliseconds < 180;
        }

        public void SetEntries(List<ModernMenuEntry> entries)
        {
            _entries.Clear();
            _entries.AddRange(entries);
            RecalculateLayout();
            Invalidate();
        }

        public void ApplyThemeOverride(bool? dark)
        {
            _themeOverride = dark;
            Invalidate();
        }

        public void SimulateEscape()
        {
            _lastDismissUtc = DateTime.UtcNow;
            Hide();
        }

        private bool IsDark()
        {
            return _themeOverride.HasValue ? _themeOverride.Value : NativeTheme.IsWindowsDarkMode();
        }

        private void RecalculateLayout()
        {
            _itemBounds.Clear();
            int y = PaddingY;
            foreach (var entry in _entries)
            {
                int h = entry.IsSeparator ? SeparatorHeight : ItemHeight;
                _itemBounds.Add(new Rectangle(PaddingX, y, MenuWidth - (PaddingX * 2), h));
                y += h;
            }
            ClientSize = new Size(MenuWidth, y + PaddingY);
        }

        private int HitTest(Point p)
        {
            for (int i = 0; i < _itemBounds.Count; i++)
            {
                if (!_entries[i].IsSeparator && _itemBounds[i].Contains(p))
                {
                    return i;
                }
            }
            return -1;
        }

        public void ShowAt(Point anchor)
        {
            Rectangle wa = Screen.FromPoint(anchor).WorkingArea;
            int x = anchor.X;
            int y = anchor.Y - Height;

            if (x + Width > wa.Right - 4) { x = wa.Right - Width - 4; }
            if (x < wa.Left + 4) { x = wa.Left + 4; }
            if (y < wa.Top + 4) { y = anchor.Y + 4; }
            if (y + Height > wa.Bottom - 4) { y = wa.Bottom - Height - 4; }
            if (y < wa.Top) { y = wa.Top; }

            Location = new Point(x, y);
            _hoverIndex = -1;
            Show();
            NativeTheme.ApplyWindowChrome(Handle, IsDark(), true);
            Activate();
            Invalidate();
        }

        public void SaveRenderToFile(string path)
        {
            using (var bmp = new Bitmap(Width, Height, PixelFormat.Format32bppArgb))
            {
                DrawToBitmap(bmp, new Rectangle(0, 0, Width, Height));
                bmp.Save(path, ImageFormat.Png);
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;

            bool dark = IsDark();
            Color bg = dark ? Color.FromArgb(22, 32, 38) : Color.FromArgb(252, 253, 254);
            Color border = dark ? Color.FromArgb(52, 74, 86) : Color.FromArgb(212, 224, 229);
            Color hoverBg = dark ? Color.FromArgb(35, 53, 63) : Color.FromArgb(234, 244, 245);
            Color textColor = dark ? Color.FromArgb(236, 244, 247) : Color.FromArgb(17, 29, 34);
            Color glyphColor = dark ? Color.FromArgb(87, 209, 220) : Color.FromArgb(12, 102, 112);
            Color dangerColor = dark ? Color.FromArgb(255, 153, 164) : Color.FromArgb(173, 38, 53);
            Color sepColor = dark ? Color.FromArgb(44, 62, 72) : Color.FromArgb(222, 232, 236);

            using (var bgBrush = new SolidBrush(bg))
            {
                g.FillRectangle(bgBrush, ClientRectangle);
            }
            using (var borderPen = new Pen(border, 1f))
            {
                g.DrawRectangle(borderPen, 0, 0, Width - 1, Height - 1);
            }

            string glyphFontName = FontExists("Segoe Fluent Icons") ? "Segoe Fluent Icons" : "Segoe MDL2 Assets";
            using (var normalFont = new Font("Segoe UI", 9.5f, FontStyle.Regular))
            using (var boldFont = new Font("Segoe UI", 9.5f, FontStyle.Bold))
            using (var glyphFont = new Font(glyphFontName, 10.5f, FontStyle.Regular))
            using (var sepPen = new Pen(sepColor, 1f))
            {
                for (int i = 0; i < _entries.Count; i++)
                {
                    ModernMenuEntry entry = _entries[i];
                    Rectangle rect = _itemBounds[i];
                    if (entry.IsSeparator)
                    {
                        int midY = rect.Top + rect.Height / 2;
                        g.DrawLine(sepPen, rect.Left + 8, midY, rect.Right - 8, midY);
                        continue;
                    }

                    if (i == _hoverIndex)
                    {
                        using (var path = RoundedRect(rect, 7))
                        using (var hb = new SolidBrush(hoverBg))
                        {
                            g.FillPath(hb, path);
                        }
                    }

                    Color fg = entry.IsDestructive ? dangerColor : textColor;
                    Color gc = entry.IsDestructive ? dangerColor : glyphColor;
                    using (var gb = new SolidBrush(gc))
                    {
                        var glyphRect = new Rectangle(rect.Left + 10, rect.Top, 22, rect.Height);
                        TextRenderer.DrawText(g, entry.Glyph, glyphFont, glyphRect, gc,
                            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding);
                    }
                    var textRect = new Rectangle(rect.Left + 38, rect.Top, rect.Width - 46, rect.Height);
                    TextRenderer.DrawText(g, entry.Text, entry.IsPrimary ? boldFont : normalFont, textRect, fg,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix);
                }
            }
        }

        private static bool FontExists(string name)
        {
            using (var f = new Font(name, 10f))
            {
                return string.Equals(f.Name, name, StringComparison.OrdinalIgnoreCase);
            }
        }

        private static GraphicsPath RoundedRect(Rectangle r, int radius)
        {
            int d = radius * 2;
            var path = new GraphicsPath();
            path.AddArc(r.Left, r.Top, d, d, 180, 90);
            path.AddArc(r.Right - d, r.Top, d, d, 270, 90);
            path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            path.AddArc(r.Left, r.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    internal static class AppIconLoader
    {
        public static Icon Load()
        {
            try
            {
                string exePath = Application.ExecutablePath;
                if (!string.IsNullOrEmpty(exePath) && File.Exists(exePath))
                {
                    Icon icon = Icon.ExtractAssociatedIcon(exePath);
                    if (icon != null) { return icon; }
                }
            }
            catch { }
            return SystemIcons.Application;
        }
    }

    internal static class LauncherUiPrefs
    {
        public static string Language = "en";
        public static string Theme = "system";

        public static string NormalizeLanguage(string value)
        {
            return string.Equals((value ?? "").Trim(), "es", StringComparison.OrdinalIgnoreCase) ? "es" : "en";
        }

        public static string NormalizeTheme(string value)
        {
            string v = (value ?? "").Trim().ToLowerInvariant();
            return (v == "light" || v == "dark") ? v : "system";
        }

        public static string T(string en, string es)
        {
            return string.Equals(Language, "es", StringComparison.OrdinalIgnoreCase) ? es : en;
        }

        public static bool? ThemeOverride()
        {
            if (Theme == "dark") { return true; }
            if (Theme == "light") { return false; }
            return null;
        }

        public static void Load(string dataDir)
        {
            try
            {
                string path = Path.Combine(dataDir, "config", "ui-preferences.json");
                if (!File.Exists(path)) { return; }
                var ser = new JavaScriptSerializer();
                var map = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
                if (map == null) { return; }
                if (map.ContainsKey("language")) { Language = NormalizeLanguage(Convert.ToString(map["language"])); }
                if (map.ContainsKey("theme")) { Theme = NormalizeTheme(Convert.ToString(map["theme"])); }
            }
            catch { }
        }

        public static void Save(string dataDir)
        {
            try
            {
                string cfgDir = Path.Combine(dataDir, "config");
                Directory.CreateDirectory(cfgDir);
                string path = Path.Combine(cfgDir, "ui-preferences.json");
                string tmp = path + ".tmp";
                var ser = new JavaScriptSerializer();
                var map = new Dictionary<string, string>
                {
                    { "language", NormalizeLanguage(Language) },
                    { "theme", NormalizeTheme(Theme) }
                };
                File.WriteAllText(tmp, ser.Serialize(map), Encoding.UTF8);
                if (File.Exists(path)) { File.Delete(path); }
                File.Move(tmp, path);
            }
            catch { }
        }
    }

    internal sealed class PreferencesDialog : Form
    {
        private readonly ComboBox _langCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Left = 140, Top = 18, Width = 200 };
        private readonly ComboBox _themeCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Left = 140, Top = 56, Width = 200 };
        private readonly Label _langLabel = new Label { Left = 18, Top = 22, Width = 115 };
        private readonly Label _themeLabel = new Label { Left = 18, Top = 60, Width = 115 };
        private readonly Button _okBtn = new Button { Left = 148, Top = 104, Width = 92, Height = 30, DialogResult = DialogResult.OK };
        private readonly Button _cancelBtn = new Button { Left = 248, Top = 104, Width = 92, Height = 30, DialogResult = DialogResult.Cancel };

        public string SelectedLanguage { get { return _langCombo.SelectedIndex == 1 ? "es" : "en"; } }
        public string SelectedTheme { get { return _themeCombo.SelectedIndex == 1 ? "light" : (_themeCombo.SelectedIndex == 2 ? "dark" : "system"); } }

        public PreferencesDialog(string lang, string theme)
        {
            Icon = AppIconLoader.Load();
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(362, 152);

            _langCombo.Items.AddRange(new object[] { "English", "Español" });
            _langCombo.SelectedIndex = string.Equals(lang, "es", StringComparison.OrdinalIgnoreCase) ? 1 : 0;

            int themeIdx = theme == "light" ? 1 : (theme == "dark" ? 2 : 0);
            RebuildThemeItems(_langCombo.SelectedIndex == 1, themeIdx);

            Controls.Add(_langLabel);
            Controls.Add(_langCombo);
            Controls.Add(_themeLabel);
            Controls.Add(_themeCombo);
            Controls.Add(_okBtn);
            Controls.Add(_cancelBtn);
            AcceptButton = _okBtn;
            CancelButton = _cancelBtn;

            _langCombo.SelectedIndexChanged += delegate
            {
                bool isEs = _langCombo.SelectedIndex == 1;
                int idx = Math.Max(0, _themeCombo.SelectedIndex);
                RebuildThemeItems(isEs, idx);
                ApplyLabels(isEs);
            };
            ApplyLabels(_langCombo.SelectedIndex == 1);
        }

        private void RebuildThemeItems(bool isEs, int selectedIndex)
        {
            _themeCombo.Items.Clear();
            _themeCombo.Items.AddRange(isEs
                ? new object[] { "Sistema", "Claro", "Oscuro" }
                : new object[] { "System", "Light", "Dark" });
            _themeCombo.SelectedIndex = Math.Max(0, Math.Min(2, selectedIndex));
        }

        private void ApplyLabels(bool isEs)
        {
            Text = isEs ? "VisionLine — Idioma y tema" : "VisionLine — Language & Theme";
            _langLabel.Text = isEs ? "Idioma:" : "Language:";
            _themeLabel.Text = isEs ? "Tema:" : "Theme:";
            _okBtn.Text = isEs ? "Guardar" : "Save";
            _cancelBtn.Text = isEs ? "Cancelar" : "Cancel";
        }
    }
}
