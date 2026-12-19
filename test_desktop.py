import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop


class DesktopTest(unittest.TestCase):
    def test_preview(self):
        try:
            root = desktop.tk.Tk()
        except desktop.tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "HOME", Path(folder)):
            ui = desktop.Window(root)
            ui.text.insert("1.0", "Пример")
            ui.groups.insert("1.0", "club123")
            ui.token.set("test-secret")
            ui.buttons[1].invoke()
            root.after(3000, root.quit)

            def done():
                if ui.busy:
                    root.after(50, done)
                else:
                    root.quit()

            done()
            root.mainloop()
            self.assertFalse(ui.busy)
            self.assertIn("без отправки: 123", ui.log.get("1.0", "end"))
            with patch.object(desktop.messagebox, "askyesno", return_value=False) as confirm:
                ui.buttons[3].invoke()
                confirm.assert_called_once()
                self.assertFalse(ui.busy)
            ui.token.set("")
            restored = desktop.Window(desktop.tk.Toplevel(root))
            self.assertEqual(restored.text.get("1.0", "end-1c"), "Пример")
            for path in Path(folder).iterdir():
                self.assertNotIn("test-secret", path.read_text())

    def test_demo(self):
        try:
            root = desktop.tk.Tk()
        except desktop.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "HOME", Path(folder)):
            for name in ("groups.example.txt", "post.example.txt"):
                (Path(folder) / name).write_bytes(Path(name).read_bytes())
            draft = Path(folder) / "post.txt"
            draft.write_text("Мой текст", encoding="utf-8")
            ui = desktop.Window(root)
            with patch.object(desktop.messagebox, "askyesno", return_value=True):
                ui.load_demo()
            root.update()
            self.assertIn("Дублей: 2", ui.summary.get())
            ui.start("")
            self.assertIn("без отправки: 123456", ui.log.get("1.0", "end"))
            self.assertEqual(draft.read_text(encoding="utf-8"), "Мой текст")
            with patch.object(desktop.messagebox, "showwarning") as warn:
                ui.start("--publish")
                warn.assert_called_once()
