$ErrorActionPreference = 'Stop'

try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
  $null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime]

  function Await($WinRtTask, $ResultType) {
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
      $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
  }

  $path = $args[0]
  if ([string]::IsNullOrWhiteSpace($path)) {
    throw 'Image path argument is required'
  }
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
  if ($null -eq $file) {
    throw "Windows StorageFile returned null for path: $path"
  }
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  if ($null -eq $stream) {
    throw 'Windows StorageFile stream could not be opened'
  }
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  if ($null -eq $decoder) {
    throw 'Windows BitmapDecoder returned null'
  }
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  if ($null -eq $bitmap) {
    throw 'Windows SoftwareBitmap returned null'
  }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if ($null -eq $engine) {
    throw 'Windows OCR engine could not be created'
  }
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  if ($null -eq $result) {
    throw 'Windows OCR RecognizeAsync returned null'
  }

  $lines = @()
  foreach ($line in $result.Lines) {
    $words = @()
    foreach ($w in $line.Words) {
      $words += [PSCustomObject]@{
        text = $w.Text
        x = [int]$w.BoundingRect.X
        y = [int]$w.BoundingRect.Y
        w = [int]$w.BoundingRect.Width
        h = [int]$w.BoundingRect.Height
      }
    }
    $lines += [PSCustomObject]@{ text = $line.Text; words = $words }
  }

  [PSCustomObject]@{
    width = [int]$bitmap.PixelWidth
    height = [int]$bitmap.PixelHeight
    lines = $lines
  } | ConvertTo-Json -Depth 6 -Compress
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
