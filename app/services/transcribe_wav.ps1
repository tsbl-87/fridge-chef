param(
    [Parameter(Mandatory = $true)][string]$AudioPath,
    [string]$Culture = "zh-CN"
)

$ErrorActionPreference = "Stop"
try {
    Add-Type -AssemblyName System.Speech
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $cultureInfo = [System.Globalization.CultureInfo]::GetCultureInfo($Culture)
    $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine($cultureInfo)
    try {
        $recognizer.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
        $recognizer.SetInputToWaveFile($AudioPath)
        $result = $recognizer.Recognize()
        if ($null -eq $result -or [string]::IsNullOrWhiteSpace($result.Text)) {
            Write-Output "__NO_SPEECH__"
        } else {
            Write-Output $result.Text
        }
    } finally {
        $recognizer.Dispose()
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
