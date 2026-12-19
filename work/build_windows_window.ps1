# Run from the repository root. Use the official SDK and the installed .NET Framework compiler.
$ErrorActionPreference = 'Stop'
$work = $PSScriptRoot
$desktop = Join-Path $work 'desktop'
$sdk = '1.0.4402.50'
$hash = 'CE932A5FC2E49A050839434EEC3D31F8FF0B7CB8E2FFCC79CB541B256F4B1F2B'
$zip = [IO.Path]::GetTempFileName()
try {
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$sdk/microsoft.web.webview2.$sdk.nupkg" -OutFile $zip -UseBasicParsing
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $hash) { throw "Unexpected WebView2 package digest" }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $package = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        foreach ($entry in 'lib/net462/Microsoft.Web.WebView2.Core.dll', 'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
                'runtimes/win-x64/native/WebView2Loader.dll', 'LICENSE.txt', 'NOTICE.txt') {
            $item = $package.GetEntry($entry)
            [IO.Compression.ZipFileExtensions]::ExtractToFile($item, (Join-Path $desktop $item.Name), $true)
        }
    } finally { $package.Dispose() }
} finally { Remove-Item -LiteralPath $zip }
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /target:winexe /platform:x64 /optimize+ /utf8output /codepage:65001 "/win32icon:$work\archiver.ico" "/out:$desktop\ArchiveWindow.exe" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/reference:$desktop\Microsoft.Web.WebView2.Core.dll" "/reference:$desktop\Microsoft.Web.WebView2.WinForms.dll" "$work\ArchiveWindow.cs"
if ($LASTEXITCODE -ne 0) { throw "C# compilation failed" }
