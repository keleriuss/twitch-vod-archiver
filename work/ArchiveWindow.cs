using System;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Drawing;
using System.Threading.Tasks;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

sealed class ArchiveWindow : Form {
    const string Home="https://vod.example/archive.html";
    readonly WebView2 view=new WebView2();
    bool done,ready;
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr w,IntPtr l);
    static readonly StreamWriter output=new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true};
    static readonly StreamReader input=new StreamReader(Console.OpenStandardInput(),Encoding.UTF8);
    [STAThread] static void Main(){
        SetProcessDPIAware(); Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new ArchiveWindow());
    }
    ArchiveWindow(){
        Text="Twitch VOD Archiver · 1.2.1 (84)";
        Icon=System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle=FormBorderStyle.None; StartPosition=FormStartPosition.CenterScreen;
        MinimumSize=new Size(720,540); Size=new Size(Math.Min(1160,Screen.PrimaryScreen.WorkingArea.Width),Math.Min(760,Screen.PrimaryScreen.WorkingArea.Height));
        BackColor=Color.FromArgb(21,22,23);Padding=new Padding(4);
        view.DefaultBackgroundColor=BackColor; view.Dock=DockStyle.Fill; Controls.Add(view);
        // Keep WebView2 active while the first frame is composed.
        Opacity=0;
        Shown+=Start;
        FormClosing+=(s,e)=>{if(!done && ready && e.CloseReason==CloseReason.UserClosing){e.Cancel=true;output.WriteLine("{\"cmd\":\"close\"}");}};
        Resize+=(s,e)=>{Padding=new Padding(WindowState==FormWindowState.Maximized?0:4);};
    }
    protected override void WndProc(ref Message msg){
        if(msg.Msg==0x84 && WindowState==FormWindowState.Normal){
            Point pt=PointToClient(Cursor.Position);
            bool l=pt.X<5,r=pt.X>=Width-5,t=pt.Y<5,b=pt.Y>=Height-5;
            int code=t?(l?13:r?14:12):b?(l?16:r?17:15):l?10:r?11:0;
            if(code!=0){msg.Result=(IntPtr)code;return;}
        }
        base.WndProc(ref msg);
    }
    void Maximize(){
        MaximizedBounds=Screen.FromControl(this).WorkingArea;
        WindowState=WindowState==FormWindowState.Maximized?FormWindowState.Normal:FormWindowState.Maximized;
    }
    void Pick(string request){
        string[] fields=request.Split(':');
        bool uk=fields.Length==3 && fields[2]=="uk";
        string path="";
        try {
            if(fields[1]=="video" || fields[1]=="TWITCH_COOKIES"){
                using(var dialog=new OpenFileDialog()){
                    dialog.RestoreDirectory=true;
                    dialog.CheckFileExists=true;
                    dialog.Title=uk?"Вибрати файл":"Choose file";
                    dialog.Filter=fields[1]=="video"
                        ? (uk?"Відео":"Video")+"|*.mp4;*.mkv;*.mov;*.ts;*.webm;*.m4v"
                        : "Cookies|*.txt|"+(uk?"Усі файли":"All files")+"|*.*";
                    if(dialog.ShowDialog(this)==DialogResult.OK)path=dialog.FileName;
                }
            }else if(fields[1]=="DOWNLOAD_DIR" || fields[1]=="ARCHIVE_DIR"){
                using(var dialog=new FolderBrowserDialog()){
                    dialog.Description=uk?"Вибрати папку":"Choose folder";
                    if(dialog.ShowDialog(this)==DialogResult.OK)path=dialog.SelectedPath;
                }
            }
        }finally{
            output.WriteLine("picked:"+Convert.ToBase64String(Encoding.UTF8.GetBytes(path)));
        }
    }
    async void GuardFirstFrame(){
        await Task.Delay(30000);
        if(!IsDisposed && !done && Opacity==0){
            output.WriteLine("{\"cmd\":\"failed\"}");
            done=true;
            Close();
        }
    }
    async void Start(object sender, EventArgs e){
        try{
            string profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"TwitchVODArchiver","WebView2");
            var env=await CoreWebView2Environment.CreateAsync(null,profile);
            await view.EnsureCoreWebView2Async(env);
            var core=view.CoreWebView2;
            using(var graphics=CreateGraphics()){
                double zoom=Math.Max(0.8,Math.Min(1.0,96.0/graphics.DpiX));
                view.ZoomFactor=zoom;
                core.NavigationCompleted+=(o,a)=>{view.ZoomFactor=zoom;};
            }
            core.Settings.AreDefaultContextMenusEnabled=true;core.Settings.AreDevToolsEnabled=false;
            // Use WebView2's native editing commands, including Paste in password fields.
            core.ContextMenuRequested+=(web,args)=>{
                if(!args.ContextMenuTarget.IsEditable) args.Handled=true;
            };
            core.Settings.IsStatusBarEnabled=false; core.Settings.IsZoomControlEnabled=false;
            core.Settings.IsPasswordAutosaveEnabled=false;core.Settings.IsGeneralAutofillEnabled=false;
            core.Settings.AreBrowserAcceleratorKeysEnabled=false;core.Settings.AreHostObjectsAllowed=false;
            core.SetVirtualHostNameToFolderMapping("vod.example",Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"view"),CoreWebView2HostResourceAccessKind.DenyCors);
            core.NavigationStarting+=(o,a)=>{if(a.Uri!=Home||ready)a.Cancel=true;};
            core.NewWindowRequested+=(o,a)=>{a.Handled=true;};
            core.PermissionRequested+=(o,a)=>{a.State=CoreWebView2PermissionState.Deny;};
            core.DownloadStarting+=(o,a)=>{a.Cancel=true;};
            core.WebMessageReceived+=(o,a)=>{
                if(a.Source!=Home)return;
                string line=a.WebMessageAsJson;
                if(line=="\"present\"" && ready){
                    if(Opacity==0){Opacity=1;view.Focus();}
                    return;
                }
                if(line=="\"minimize\"")WindowState=FormWindowState.Minimized;
                else if(line=="\"maximize\"")Maximize();
                else if(line=="\"drag\""){ReleaseCapture();SendMessage(Handle,0x00a1,(IntPtr)2,IntPtr.Zero);}
                else if(line=="\"light\""||line=="\"dark\""){
                    BackColor=line=="\"dark\""?Color.FromArgb(21,22,23):Color.FromArgb(247,248,248);
                    core.Profile.PreferredColorScheme=line=="\"dark\""?CoreWebView2PreferredColorScheme.Dark:CoreWebView2PreferredColorScheme.Light;
                }
                else if(line.StartsWith("{")){ready=true;output.WriteLine(line);}
            };
            core.ProcessFailed+=(o,a)=>{if(a.ProcessFailedKind==CoreWebView2ProcessFailedKind.RenderProcessExited){done=true;Close();}};
            core.Navigate(Home);
            GuardFirstFrame();
            while(!IsDisposed){
                string line=await Task.Run(()=>input.ReadLine());
                if(line==null||line=="exit"){done=true;Close();break;}
                if(line=="focus"){Activate();continue;}
                if(ready && line.StartsWith("picker:")){Pick(line);continue;}
                if(ready)core.PostWebMessageAsJson(line);
            }
        } catch(Exception ex){
            if(!IsDisposed){output.WriteLine("{\"cmd\":\"failed\"}");done=true;Close();}
        }
    }
}
