# Рисует иконку-сундук во всех размерах и собирает ICO из PNG-кадров.
# Запуск только из Windows PowerShell 5.1 (в pwsh 7 System.Drawing так не подключается):
#   powershell -ExecutionPolicy Bypass -File scripts\make_icon.ps1
# Файл в UTF-8 с BOM, иначе PowerShell 5.1 ломает кириллицу.
# По умолчанию пишет в assets\icon.ico. -PreviewDir сохраняет ещё и PNG каждого размера.
param([string]$OutIco = (Join-Path $PSScriptRoot '..\assets\icon.ico'), [string]$PreviewDir)
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

public static class ChestIcon {
    static Color C(string hex, int a = 255) { var c = ColorTranslator.FromHtml(hex); return Color.FromArgb(a, c); }

    static GraphicsPath Round(float x, float y, float w, float h, float r) {
        var p = new GraphicsPath(); float d = r * 2;
        p.AddArc(x, y, d, d, 180, 90); p.AddArc(x + w - d, y, d, d, 270, 90);
        p.AddArc(x + w - d, y + h - d, d, d, 0, 90); p.AddArc(x, y + h - d, d, d, 90, 90);
        p.CloseFigure(); return p;
    }

    public static byte[] Render(int size) {
        using (var bmp = new Bitmap(size, size, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bmp)) {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.Transparent);
            g.ScaleTransform(size / 64f, size / 64f);
            bool small = size <= 24;
            // на маленьких размерах линии толще, иначе они пропадают
            float k = small ? 1.4f : 1f;

            using (var bg = Round(2, 2, 60, 60, 12)) {
                using (var b = new SolidBrush(C("#1c1510"))) g.FillPath(b, bg);
                using (var p = new Pen(C("#6b4a1f"), 2)) g.DrawPath(p, bg);
            }
            var lid = new GraphicsPath();
            lid.AddBezier(12, 26, 12, 18, 18.67f, 14, 32, 14);
            lid.AddBezier(32, 14, 45.33f, 14, 52, 18, 52, 26);
            lid.CloseFigure();
            var chest = new GraphicsPath();
            chest.AddPath(lid, false);
            chest.AddRectangle(new RectangleF(12, 26, 40, 24));

            using (var gold = new Pen(C("#c9a24a"), 2.5f * k)) {
                using (var b = new SolidBrush(C("#6b4a1f"))) g.FillRectangle(b, 12, 26, 40, 24);
                g.DrawRectangle(gold, 12, 26, 40, 24);
                using (var b = new SolidBrush(C("#80592a"))) g.FillPath(b, lid);
                g.DrawPath(gold, lid);
            }
            using (var b = new SolidBrush(C("#c9a24a"))) g.FillRectangle(b, 12, 25, 40, 4);
            if (!small) {
                // ремни внутри контура сундука
                g.SetClip(chest);
                using (var p = new Pen(C("#c9a24a", 153), 2)) { g.DrawLine(p, 20, 14, 20, 50); g.DrawLine(p, 44, 14, 44, 50); }
                g.ResetClip();
            }
            using (var lockPath = Round(28, 28, 8, 10, 1.5f)) {
                using (var b = new SolidBrush(C("#f0d48a"))) g.FillPath(b, lockPath);
                if (!small) using (var p = new Pen(C("#1c1510"), 1)) g.DrawPath(p, lockPath);
            }
            if (!small) using (var b = new SolidBrush(C("#1c1510"))) g.FillEllipse(b, 30.4f, 30.4f, 3.2f, 3.2f);

            using (var ms = new MemoryStream()) { bmp.Save(ms, ImageFormat.Png); return ms.ToArray(); }
        }
    }

    public static void WriteIco(string path, int[] sizes, string previewDir) {
        var frames = new byte[sizes.Length][];
        for (int i = 0; i < sizes.Length; i++) {
            frames[i] = Render(sizes[i]);
            if (previewDir != null) File.WriteAllBytes(Path.Combine(previewDir, "chest" + sizes[i] + ".png"), frames[i]);
        }
        using (var w = new BinaryWriter(File.Create(path))) {
            w.Write((ushort)0); w.Write((ushort)1); w.Write((ushort)sizes.Length);
            int offset = 6 + 16 * sizes.Length;
            for (int i = 0; i < sizes.Length; i++) {
                byte s = (byte)(sizes[i] >= 256 ? 0 : sizes[i]);
                w.Write(s); w.Write(s); w.Write((byte)0); w.Write((byte)0);
                w.Write((ushort)1); w.Write((ushort)32);
                w.Write(frames[i].Length); w.Write(offset);
                offset += frames[i].Length;
            }
            foreach (var f in frames) w.Write(f);
        }
    }
}
'@
$ErrorActionPreference = 'Stop'
# Обычный $null .NET получил бы как пустую строку и сохранил бы PNG в текущую папку
$preview = if ($PreviewDir) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PreviewDir) } else { [NullString]::Value }
$OutIco = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutIco)
[ChestIcon]::WriteIco($OutIco, [int[]](16, 24, 32, 48, 64, 128, 256), $preview)
Write-Host "Готово: $OutIco"
