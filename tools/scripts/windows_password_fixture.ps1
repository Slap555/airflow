# Run from a normal (non-elevated) Windows PowerShell.
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Airflow P0 - dummy password control'
$form.Width = 420
$form.Height = 145
$form.TopMost = $true
$box = New-Object System.Windows.Forms.TextBox
$box.UseSystemPasswordChar = $true
$box.Text = 'dummy-not-a-password'
$box.Left = 20
$box.Top = 25
$box.Width = 350
$form.Controls.Add($box)
$form.Add_Shown({ $box.Focus(); $box.SelectAll() })
[void]$form.ShowDialog()
$form.Dispose()
