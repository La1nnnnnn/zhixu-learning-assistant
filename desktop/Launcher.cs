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
#if PORTABLE
            if (!Environment.Is64BitOperatingSystem)
                throw new PlatformNotSupportedException("请在 64 位 Windows 上运行知序。");
            root = Path.Combine(root, "program");
            foreach (string file in new string[] { @"desktop\portable.flag", @"desktop\zhixu.ico",
                @"desktop\start_server.py", @"_runtime\pythonw.exe", @"_runtime\python.exe",
                @"app\frontend\index.html", @"models\bge-small-zh-v1.5\onnx\model.onnx",
                @"models\bge-reranker-base\onnx\model_quantized.onnx" }) {
                if (!File.Exists(Path.Combine(root, file)))
                    throw new FileNotFoundException("缺少 program\\" + file);
            }
#endif
            string entry = Path.Combine(root, "desktop", "main.py");
            if (!File.Exists(entry)) throw new FileNotFoundException("缺少 desktop\\main.py");
            Process.Start(new ProcessStartInfo(Path.Combine(root, "_runtime", "pythonw.exe"),
                "-B \"" + entry + "\"") { UseShellExecute = false, WorkingDirectory = root });
        } catch (Exception e) {
#if PORTABLE
            MessageBox.Show("请先完整解压到可写的本地目录，保留知序.exe 旁的 program 文件夹。\n" + e.Message, "知序 · 免安装版");
#else
            MessageBox.Show("请将知序.exe 保留在安装目录内，检查 desktop 和 _runtime 目录。缺少文件时请重新运行 setup-desktop.ps1。\n" + e.Message, "知序启动失败");
#endif
        }
    }
}
