using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyTitle("知序")]
[assembly: AssemblyProduct("知序 · 桌面体验版")]
static class Launcher {
    [STAThread]
    static void Main() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            string entry = Path.Combine(root, "desktop", "main.py");
            if (!File.Exists(entry)) throw new FileNotFoundException("缺少 desktop\\main.py");
            Process.Start(new ProcessStartInfo(Path.Combine(root, "_runtime", "pythonw.exe"),
                "-B \"" + entry + "\"") { UseShellExecute = false, WorkingDirectory = root });
        } catch (Exception e) {
            MessageBox.Show("请将知序.exe 保留在安装目录内，检查 desktop 和 _runtime 目录。缺少文件时请重新运行 setup-desktop.ps1。\n" + e.Message, "知序启动失败");
        }
    }
}
