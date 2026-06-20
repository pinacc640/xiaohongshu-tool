# auto_fix_routes.ps1 - 后台自动检测并修复网络路由
# 启动后隐藏运行：powershell -WindowStyle Hidden -File auto_fix_routes.ps1

while ($true) {
    $routes_ok = $true

    # 检查 Cloudflare 路由
    $cf = route print -4 198.41.192.0 2>$null | Select-String "198.41"
    if (-not $cf) { $routes_ok = $false }

    # 检查 OpenAI 路由
    $oa = route print -4 199.16.156.0 2>$null | Select-String "199.16"
    if (-not $oa) { $routes_ok = $false }

    if (-not $routes_ok) {
        # 获取当前 WLAN 网关
        $gw = (Get-NetRoute -DestinationPrefix "0.0.0.0/0" | Where-Object InterfaceAlias -eq "WLAN").NextHop
        if ($gw) {
            route add -p 198.41.192.0 mask 255.255.192.0 $gw IF 22 >$null 2>&1
            route add -p 199.16.156.0 mask 255.255.252.0 $gw IF 22 >$null 2>&1
        }
    }

    Start-Sleep -Seconds 30
}
