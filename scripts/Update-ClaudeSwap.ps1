function Update-ClaudeSwap {
    [CmdletBinding(SupportsShouldProcess)]
    param([switch]$CheckOnly)

    $repo = 'Aman-Agnihotri/claude-swap'
    $headers = @{ 'User-Agent' = 'Aman-ClaudeSwap-Updater'; Accept = 'application/vnd.github+json' }
    $releases = @(Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases?per_page=100" -Headers $headers -ErrorAction Stop)
    $candidates = @(
        foreach ($release in $releases) {
            if (-not $release.draft -and -not $release.prerelease -and
                $release.tag_name -match '^v(\d+\.\d+\.\d+)-aman\.(\d+)$') {
                [pscustomobject]@{
                    Tag = $release.tag_name
                    Base = [version]$Matches[1]
                    Revision = [int]$Matches[2]
                    Expected = "$($Matches[1])+aman.$($Matches[2])"
                    Url = $release.html_url
                }
            }
        }
    )
    # The existing, manually tested baseline predates automated releases.
    $candidates += [pscustomobject]@{
        Tag = 'v1.6.0-aman.1'
        Base = [version]'1.6.0'
        Revision = 1
        Expected = '1.6.0+aman.1'
        Url = "https://github.com/$repo/tree/v1.6.0-aman.1"
    }
    $target = $candidates | Sort-Object Base, Revision -Descending | Select-Object -First 1
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'uv is not available on PATH.'
    }
    $installed = $null
    if (Get-Command cswap -ErrorAction SilentlyContinue) {
        $installed = (& cswap --version | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { throw 'Cannot determine installed version.' }
    }
    Write-Host "Installed: $installed"
    Write-Host "Latest custom build: $($target.Expected)"
    Write-Host "Source: $($target.Url)"
    if ($installed -match '^cswap (\d+\.\d+\.\d+)\+aman\.(\d+)$') {
        $base = [version]$Matches[1]
        $rev = [int]$Matches[2]
        if ($base -gt $target.Base -or ($base -eq $target.Base -and $rev -ge $target.Revision)) {
            Write-Host 'Already up to date (or newer).'
            return
        }
    } elseif ($installed -and $installed -notmatch '^cswap 0\.30\.0b1$') {
        throw 'Installed version is not a recognized custom build. Review manually before replacing it.'
    }
    if ($CheckOnly) { return }
    if (Get-Process -Name cswap,claude-swap,claude -ErrorAction SilentlyContinue) {
        throw 'Close Claude Code and Claude Swap sessions before updating.'
    }
    Write-Host 'Keep a current encrypted backup of account data before upgrading.'
    if (-not $PSCmdlet.ShouldProcess($target.Expected, 'Install custom Claude Swap from GitHub')) { return }
    if ((Read-Host 'Type YES to install this custom build') -cne 'YES') { return }
    & uv tool install --force "git+https://github.com/$repo.git@$($target.Tag)"
    if ($LASTEXITCODE -ne 0) { throw 'uv installation failed.' }
    $actual = (& cswap --version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $actual -ne "cswap $($target.Expected)") {
        throw "Unexpected version after installation: $actual"
    }
    Write-Host "Installed $actual"
}
