$dest = "D:\Python\windows-tools"
$packages = @{
    "System.Memory"                         = "4.5.5"
    "System.Runtime.CompilerServices.Unsafe" = "6.0.0"
    "System.Buffers"                        = "4.5.1"
    "System.Numerics.Vectors"               = "4.5.0"
    "System.Threading.Tasks.Extensions"     = "4.5.4"
}

foreach ($name in $packages.Keys) {
    $ver = $packages[$name]
    $zip = Join-Path $env:TEMP "$name.zip"
    $out = Join-Path $env:TEMP $name

    Write-Host "Downloading $name $ver"
    Invoke-WebRequest -Uri "https://www.nuget.org/api/v2/package/$name/$ver" -OutFile $zip
    if (Test-Path $out) { Remove-Item $out -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $out -Force

    $dll = Get-ChildItem "$out\lib\*\$name.dll" |
        Sort-Object { $_.Directory.Name -notlike "net461*" } |
        Select-Object -First 1
    if ($dll) {
        Copy-Item $dll.FullName $dest -Force
        Unblock-File -Path (Join-Path $dest "$name.dll")
        Write-Host "  copied $($dll.Directory.Name)\$name.dll"
    } else {
        Write-Host "  no DLL found for $name" -ForegroundColor Yellow
    }
}
Write-Host "Done."