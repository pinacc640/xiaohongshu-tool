param([switch]$Preview = $true)

$SKILLS_DIR = Join-Path (Split-Path $PSScriptRoot) "XiaohongshuSkills"
$OUTPUT_DIR = Join-Path $PSScriptRoot "output"
$env:PYTHONIOENCODING = "utf-8"

# 确保 Chrome 就绪
Set-Location $SKILLS_DIR
python scripts\chrome_launcher.py --kill 2>$null
Start-Sleep 2
python scripts\chrome_launcher.py 2>$null
Start-Sleep 2

# 遍历笔记
$notes = Get-ChildItem $OUTPUT_DIR -Directory -Filter "note_*" | Sort-Object Name
$total = $notes.Count
$success = 0

foreach ($note in $notes) {
    $metaFile = Join-Path $note.FullName "note.json"
    $title = (Get-Content $metaFile -Encoding UTF8 | ConvertFrom-Json).title
    $body = (Get-Content $metaFile -Encoding UTF8 | ConvertFrom-Json).body
    $tags = ((Get-Content $metaFile -Encoding UTF8 | ConvertFrom-Json).tags) -join " "
    $content = "$body`n`n$tags"

    $images = @()
    $cover = Join-Path $note.FullName "cover.png"
    if (Test-Path $cover) { $images += $cover }
    $images += Get-ChildItem $note.FullName -Filter "detail_*.png" | Sort-Object Name | % { $_.FullName }

    Write-Host "[$($note.Name)] $title"
    Write-Host "  图片: $($images.Count) 张"

    $imgArgs = ""
    foreach ($img in $images) { $imgArgs += "--images `"$img`" " }

    $cmd = "python scripts\publish_pipeline.py --headless --title `"$title`" --content `"$content`" $imgArgs"
    if ($Preview) { $cmd += " --preview" }

    $result = & cmd /c "cd /d $SKILLS_DIR && $env:PYTHONIOENCODING=utf-8 && $cmd 2>&1"
    $result | Select-String -Pattern "FILL_STATUS|Title set|Images uploaded|Content set|Uploading|READY|error button|Done|Login confirmed" | ForEach-Object { Write-Host "  $_" }

    if ($LASTEXITCODE -eq 0 -or $result -match "FILL_STATUS: READY_TO_PUBLISH") {
        $success++
    }
}

Write-Host "`n完成: $success/$total 篇"
Write-Host "去 Chrome 窗口检查，手动点发布"
