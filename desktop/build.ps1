# Run with Windows PowerShell or pwsh. Convert the existing SVG paths into a multi-size ICO.
param([switch]$Portable)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot)
Add-Type -AssemblyName PresentationCore,WindowsBase
[xml]$svg=Get-Content -LiteralPath app/frontend/favicon.svg -Encoding UTF8 -Raw
$sizes=16,24,32,48,64,128,256
$icons=New-Object System.Collections.ArrayList
foreach($size in $sizes){
    $drawing=New-Object Windows.Media.DrawingVisual
    $ctx=$drawing.RenderOpen()
    $ctx.PushTransform([Windows.Media.ScaleTransform]::new($size/16,$size/16))
    foreach($path in $svg.svg.path){
        $ctx.DrawGeometry([Windows.Media.BrushConverter]::new().ConvertFromString($path.fill),$null,[Windows.Media.Geometry]::Parse($path.d))
    }
    $ctx.Pop()
    $ctx.Close()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new($size,$size,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($drawing)
    $png=New-Object Windows.Media.Imaging.PngBitmapEncoder
    $png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $buffer=New-Object IO.MemoryStream
    $png.Save($buffer)
    [void]$icons.Add($buffer.ToArray())
    $buffer.Dispose()
}
$writer=[IO.BinaryWriter]::new([IO.File]::Create("$PSScriptRoot\zhixu.ico"))
try {
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset=6+16*$sizes.Count
    for($i=0;$i -lt $sizes.Count;$i++){
        $w=[byte]($sizes[$i]%256)
        $writer.Write([byte[]]@($w,$w,0,0,1,0,32,0))
        $writer.Write([uint32]$icons[$i].Length)
        $writer.Write([uint32]$offset)
        $offset+=$icons[$i].Length
    }
    foreach($icon in $icons){$writer.Write([byte[]]$icon)}
} finally {$writer.Dispose()}
$options=@('/out:知序.exe')
if ($Portable) {$options=@('/define:PORTABLE','/out:desktop\portable.exe')}
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /codepage:65001 /win32icon:desktop\zhixu.ico @options desktop\Launcher.cs
if($LASTEXITCODE){throw 'Launcher build failed'}
