$t = Get-ScheduledTask -TaskName 'AEGIS_UptimeStart' -ErrorAction SilentlyContinue
if ($t) {
    $i = $t | Get-ScheduledTaskInfo
    Write-Host ("State: " + $t.State)
    Write-Host ("LastRun: " + $i.LastRunTime)
    Write-Host ("LastResult: " + $i.LastTaskResult)
    Write-Host ("NextRun: " + $i.NextRunTime)
    foreach ($tr in $t.Triggers) {
        Write-Host ("Trigger: " + $tr.CimClass.CimClassName + " StartBoundary=" + $tr.StartBoundary + " Enabled=" + $tr.Enabled)
    }
    $s = $t.Settings
    Write-Host ("WakeToRun=" + $s.WakeToRun + " StartWhenAvailable=" + $s.StartWhenAvailable + " DisallowBatt=" + $s.DisallowStartIfOnBatteries + " StopOnBatt=" + $s.StopIfGoingOnBatteries)
} else {
    Write-Host "TASK NOT FOUND"
}
