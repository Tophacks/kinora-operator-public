# Install Kinora Operator 0.12.0-preview.1

Demonstration release for Windows 10 (version 2004 or later) and Windows 11, 64-bit. It needs about 100 MB of disk space. You
do not need administrator rights, Python or Git.

1. Check the download. Open PowerShell in the folder that holds the installer and run:

   ```powershell
   Get-FileHash .\KinoraOperator-0.12.0-preview.1-x64-Setup.exe -Algorithm SHA256
   ```

   The result must be the same as the line in `SHA256SUMS.txt`. If it is not, do not run the file.
2. Open the installer. This release has no publisher certificate, so Windows shows "Windows protected your PC". If the
   checksum was right, choose *More info*, then *Run anyway*. On a company computer this may be blocked; ask your administrator.
3. Follow the pages. *System readiness* lists what the computer has. Nothing on it has to be
   installed for the demonstration.
4. Under *Update preferences*, leave *Install updates automatically without confirmation* off.
5. Open Kinora Operator. It starts with **Start**, where you can run the demonstration.

If Microsoft Edge WebView2 is missing, Operator opens in your browser instead of its own window.

## If it does not start

Look in `%LOCALAPPDATA%\Kinora\Operator\logs`. `crash.log` says why a start failed.

## Remove it

*Settings, Apps, Kinora Operator, Uninstall*. You are asked whether to delete your settings and data too. The default is No.
