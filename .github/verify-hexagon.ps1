# Validate the actual asset digests selected by the resolver before signing a catalog.
param([Parameter(Mandatory)] [string] $Catalog)
$ErrorActionPreference = 'Stop'
$records = Get-Content -Raw -LiteralPath $Catalog | ConvertFrom-Json -AsHashtable
$tool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
foreach ($component in 'assistant','speech') {
    $record = $records["WindowsAarch64/$component-hexagon"]
    if (!$record) { continue }
    $tag = "runtime-hexagon-v1-$($record.revision)"
    $name = "sonafolio-$component-hexagon-windows-arm64.zip"
    $expected = "https://github.com/acourtiol/sonafolio-runtimes/releases/download/$tag/$name"
    $entry = if ($component -eq 'assistant') { 'llama-server.exe' } else { 'whisper-cli.exe' }
    if ($record.version -cne $tag -or $record.entry -cne $entry -or $record.assets.Count -ne 1 -or
        $record.assets[0].url -cne $expected -or $tag -notmatch '^runtime-hexagon-v1-[1-9][0-9]*$') {
        throw 'Unexpected Hexagon package source or entry point'
    }
    $root = Join-Path $env:RUNNER_TEMP $component
    Invoke-WebRequest -Uri $expected -OutFile "$root.zip"
    if ((Get-FileHash "$root.zip").Hash -ne $record.assets[0].sha256 -or
        (Get-Item "$root.zip").Length -ne $record.assets[0].bytes) { throw 'Hexagon archive changed' }
    Expand-Archive -LiteralPath "$root.zip" -DestinationPath $root
    $exe = [IO.File]::ReadAllBytes("$root/$entry")
    if ([BitConverter]::ToUInt16($exe, [BitConverter]::ToInt32($exe, 60) + 4) -ne 0xaa64) {
        throw 'Expected a native Windows ARM64 executable'
    }
    $libs = @(Get-ChildItem $root -File -Recurse -Filter '*.so')
    if (!($libs.Name -match '^libggml-htp-v[0-9]+\.so$')) { throw 'Missing Hexagon HTP libraries' }
    foreach ($lib in $libs) {
        & $tool.FullName verify /pa /v /c "$root/hexagon.cat" $lib.FullName
        if ($LASTEXITCODE) { throw "HTP catalog verification failed for $($lib.Name)" }
    }
}
