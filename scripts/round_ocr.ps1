# Windows PowerShell 5.1 provides the .NET Framework WinRT projection and AsTask bridge.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Write-Response($response) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $response -Compress))
}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapAlphaMode, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrEngine, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrResult, Windows, ContentType=WindowsRuntime]
    $null = [Windows.Globalization.Language, Windows, ContentType=WindowsRuntime]

    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
        $_.GetGenericArguments().Length -eq 1 -and $_.GetParameters().Length -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    if ($null -eq $asTask) {
        throw 'The Windows Runtime async operation bridge is unavailable.'
    }

    if ($env:MIDWAY_OCR_LANGUAGE) {
        $language = [Windows.Globalization.Language]::new($env:MIDWAY_OCR_LANGUAGE)
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    } else {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    }
    if ($null -eq $engine) {
        throw 'Windows OCR has no installed recognition language matching the application settings.'
    }
    Write-Response @{status = 'ready'}
} catch {
    Write-Response @{status = 'error'; error = $_.Exception.Message}
    exit 1
}

function Wait-WinRtOperation($operation, [Type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

while ($null -ne ($line = [Console]::ReadLine())) {
    $stream = $null
    $randomAccess = $null
    $bitmap = $null
    try {
        $request = ConvertFrom-Json -InputObject $line
        $bytes = [Convert]::FromBase64String($request.png)
        $stream = [IO.MemoryStream]::new($bytes, $false)
        $randomAccess = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
        $decoder = Wait-WinRtOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($randomAccess)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $operation = $decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
            [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied
        )
        $bitmap = Wait-WinRtOperation $operation ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Wait-WinRtOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        if ($request.lines) {
            $lines = @()
            foreach ($ln in $result.Lines) {
                $minX = [double]::PositiveInfinity
                $minY = [double]::PositiveInfinity
                $maxX = 0.0
                $maxY = 0.0
                foreach ($w in $ln.Words) {
                    $r = $w.BoundingRect
                    if ($r.X -lt $minX) { $minX = $r.X }
                    if ($r.Y -lt $minY) { $minY = $r.Y }
                    if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                    if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
                }
                if ($maxX -gt $minX -and $maxY -gt $minY) {
                    $lines += @{
                        text = [string]$ln.Text
                        x = [math]::Round($minX, 1)
                        y = [math]::Round($minY, 1)
                        w = [math]::Round($maxX - $minX, 1)
                        h = [math]::Round($maxY - $minY, 1)
                    }
                }
            }
            Write-Response @{status = 'ok'; text = [string]$result.Text; lines = $lines}
        } else {
            Write-Response @{status = 'ok'; text = [string]$result.Text}
        }
    } catch {
        Write-Response @{status = 'error'; error = $_.Exception.Message}
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $randomAccess) { $randomAccess.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
}
