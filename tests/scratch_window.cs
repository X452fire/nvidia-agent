using System; using System.Drawing; using System.IO; using System.Collections.Generic; using System.Runtime.InteropServices; using System.Windows.Forms;
class Scratch : Form {
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr v);
  static string path; int count = 0; Rectangle box; Point grab; bool held; List<string> log = new List<string>(); Label shown; ListBox rows; TextBox name, note; Panel board, pad; Timer t;
  void Put(string s) { log.Add(DateTime.Now.ToString("HH:mm:ss.fff") + "\t" + s); Save(); }
  void Save() { try { File.WriteAllLines(path, log.ToArray()); } catch (IOException) { } }
  T Add<T>(T c, string n, int x, int y, int w, int h) where T : Control { c.AccessibleName = n; c.SetBounds(x, y, w, h); Controls.Add(c); return c; }
  Scratch() {
    Text = "Scratch test window"; StartPosition = FormStartPosition.Manual; SetBounds(420, 220, 1200, 860); Font = new Font("Segoe UI", 11); KeyPreview = true;
    Button up = Add(new Button(), "Count up", 20, 20, 160, 50); up.Text = "Count up"; up.Click += delegate { count++; shown.Text = "Count: " + count; Put("count " + count); };
    Button dead = Add(new Button(), "Dead button", 200, 20, 160, 50); dead.Text = "Dead button"; dead.Click += delegate { Put("dead"); };
    shown = Add(new Label(), "Count", 380, 32, 200, 40); shown.Text = "Count: 0";
    name = Add(new TextBox(), "Name", 20, 90, 520, 40); name.TextChanged += delegate { Put("name " + name.Text); };
    TextBox pw = Add(new TextBox(), "Password", 580, 90, 300, 40); pw.UseSystemPasswordChar = true; pw.TextChanged += delegate { Put("PASSWORD TOUCHED"); };
    note = Add(new TextBox(), "Note", 20, 150, 520, 200); note.Multiline = true; note.AcceptsReturn = true; note.TextChanged += delegate { Put("note " + note.Text.Replace("\r", "").Replace("\n", "|")); };
    rows = Add(new ListBox(), "Rows", 580, 150, 300, 200); for (int i = 1; i <= 300; i++) rows.Items.Add("Row " + i);
    board = Add(new Panel(), "Board", 20, 380, 860, 400); board.BackColor = Color.White; board.BorderStyle = BorderStyle.FixedSingle; box = new Rectangle(60, 60, 80, 80);
    board.Paint += delegate(object o, PaintEventArgs e) { e.Graphics.FillRectangle(Brushes.SteelBlue, box); e.Graphics.DrawRectangle(Pens.Red, 600, 240, 120, 120); };
    board.MouseDown += delegate(object o, MouseEventArgs e) { Point p = board.PointToScreen(e.Location); Put("down " + e.Button + " " + p.X + " " + p.Y + " clicks " + e.Clicks + " keys " + ModifierKeys); if (box.Contains(e.Location)) { held = true; grab = new Point(e.X - box.X, e.Y - box.Y); } };
    board.MouseMove += delegate(object o, MouseEventArgs e) { if (held) { box.Location = new Point(e.X - grab.X, e.Y - grab.Y); board.Invalidate(); } };
    board.MouseUp += delegate(object o, MouseEventArgs e) { if (held) Put("box " + box.X + " " + box.Y); else Put("up " + e.Button); held = false; };
    pad = Add(new Panel(), "Pad", 910, 150, 240, 200); pad.BackColor = Color.LightYellow;
    KeyDown += delegate(object o, KeyEventArgs e) { Put("key " + e.KeyData); if (e.KeyData == (Keys.Control | Keys.L)) { BackColor = BackColor == Color.PaleGreen ? SystemColors.Control : Color.PaleGreen; e.SuppressKeyPress = true; } };
    KeyUp += delegate(object o, KeyEventArgs e) { Put("keyup " + e.KeyCode); };
    int top = 0; t = new Timer(); t.Interval = 50; t.Tick += delegate { if (rows.TopIndex != top) { top = rows.TopIndex; Put("top " + top); } }; t.Start();
    Shown += delegate { Point a = board.PointToScreen(Point.Empty); Put("board " + a.X + " " + a.Y + " dpi " + DeviceDpiSafe()); };
  }
  int DeviceDpiSafe() { using (Graphics g = CreateGraphics()) return (int)g.DpiX; }
  [STAThread] static void Main(string[] a) { path = a[0]; SetProcessDpiAwarenessContext((IntPtr)(-4)); Application.EnableVisualStyles(); Application.Run(new Scratch()); }
}
