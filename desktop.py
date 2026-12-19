"""Оконный интерфейс VK Post."""
import contextlib
import os
from pathlib import Path
import queue
import sqlite3
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import vk_post

HOME = vk_post.ROOT


class Output(queue.Queue):
    def write(self, text):
        self.put(text)
        return len(text)

    def flush(self):
        pass


def execute(args, token, output):
    old = os.environ.get("VK_TOKEN")
    try:
        os.environ["VK_TOKEN"] = token
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = vk_post.main(args)
            except SystemExit as exc:
                code = exc.code
        output.put("\nЕсть ошибки" if code else "\nГотово")
    except Exception as exc:
        output.put(f"\nОстановка: {exc}")
    finally:
        if old is None:
            os.environ.pop("VK_TOKEN", None)
        else:
            os.environ["VK_TOKEN"] = old
        output.put(None)


def read(name, default=""):
    path = HOME / name
    return path.read_text(encoding="utf-8-sig") if path.exists() else default


class Window:
    def __init__(self, root):
        self.root = root
        root.title("VK Post  •  Объявления")
        root.minsize(740, 580)
        root.geometry("940x690")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background="#edf2f8", foreground="#172946", font=("Segoe UI", 10))
        style.configure("TButton", padding=7, background="#ffffff", bordercolor="#ced9e7")
        style.map("TButton", background=[("active", "#dce9fc")])
        style.configure("Primary.TButton", background="#2364ce", foreground="white")
        style.map("Primary.TButton", background=[("active", "#18489b"), ("disabled", "#cad7ec")])
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=3)
        panel.columnconfigure(1, weight=2)
        panel.rowconfigure(2, weight=3)
        panel.rowconfigure(7, weight=2)
        ttk.Label(panel, text="VK Post", font=("Segoe UI", 20, "bold")).grid(sticky="w")
        self.status = tk.StringVar(value="Предпросмотр работает без токена")
        ttk.Label(panel, textvariable=self.status).grid(row=0, column=1, sticky="e")

        def editor(col, label, content):
            ttk.Label(panel, textvariable=label).grid(row=1, column=col, sticky="w", pady=8)
            box = ScrolledText(panel, width=25, height=9, wrap="word", undo=True,
                               relief="flat", fg="#172946", padx=13, pady=12, font=("Segoe UI", 11))
            box.grid(row=2, column=col, sticky="nsew", padx=(0, 6))
            box.insert("1.0", content)
            return box

        self.caption = tk.StringVar()
        self.summary = tk.StringVar()
        self.text = editor(0, self.caption, read("post.txt"))
        self.groups = editor(1, self.summary, read("groups.txt"))
        for box in (self.text, self.groups):
            box.edit_reset()
            box.edit_modified(False)
            box.bind("<<Modified>>", self.update_counts)
        self.update_counts()
        default = HOME / "image.jpg"
        self.photo = tk.StringVar(value=read("image.path", str(default) if default.exists() else ""))
        self.token = tk.StringVar(value=os.getenv("VK_TOKEN", ""))
        self.personal = tk.BooleanVar()

        def line(row):
            frame = ttk.Frame(panel)
            frame.grid(row=row, columnspan=2, sticky="ew", pady=5)
            return frame

        pic = line(3)
        ttk.Button(pic, text="Выбрать фото", command=self.choose).pack(side="left")
        ttk.Button(pic, text="Без фото", command=lambda: self.photo.set("")).pack(side="right")
        ttk.Entry(pic, textvariable=self.photo, state="readonly").pack(fill="x", padx=6)
        auth = line(4)
        ttk.Label(auth, text="Токен VK · только на сеанс").pack(side="left")
        ttk.Checkbutton(auth, text="При отказе 214 отправить от себя",
                        variable=self.personal).pack(side="right")
        ttk.Entry(auth, textvariable=self.token, show="*").pack(fill="x", padx=8)
        bar = line(5)
        self.buttons = []
        for label, mode in [("Сохранить", "save"), ("Предпросмотр", ""),
                            ("Проверить группы", "--check"), ("Опубликовать…", "--publish")]:
            button = ttk.Button(bar, text=label, command=lambda m=mode: self.start(m))
            if not mode:
                button.configure(style="Primary.TButton")
            button.pack(side="left", expand=True, fill="x", padx=2)
            self.buttons.append(button)
        tools = line(6)
        ttk.Label(tools, text="Журнал").pack(side="left")
        self.demo = ttk.Button(tools, text="Загрузить пример", command=self.load_demo)
        self.demo.pack(side="right")
        ttk.Button(tools, text="История", command=self.history).pack(side="right", padx=6)
        self.log = ScrolledText(panel, height=7, wrap="word", state="disabled",
                                bg="#152842", fg="#def1ff", relief="flat", padx=12, pady=10)
        self.log.grid(row=7, columnspan=2, sticky="nsew")
        self.output = Output()
        self.busy = False

    def update_counts(self, event=None):
        if event:
            if not event.widget.edit_modified():
                return
            event.widget.edit_modified(False)
        size = len(self.text.get("1.0", "end-1c").strip())
        self.caption.set(f"Текст   ·   {size} / 15 800")
        content = self.groups.get("1.0", "end-1c")
        lines = sum(bool(line.partition("#")[0].strip()) for line in content.splitlines())
        if not lines:
            self.summary.set("Группы   ·   одна ссылка на строку")
            return
        try:
            count = len(vk_post.parse_groups(content))
            self.summary.set(f"Адресов без повторов: {count}   ·   Дублей: {lines - count}")
        except ValueError as exc:
            self.summary.set(str(exc))

    def load_demo(self):
        if self.busy:
            return
        if any(box.get("1.0", "end-1c") for box in (self.text, self.groups)) or self.photo.get():
            if not messagebox.askyesno("Пример", "Заменить текст, список и фото в редакторе?",
                                       default="no"):
                return
        try:
            post, groups = read("post.example.txt"), read("groups.example.txt")
            if not post or not groups:
                raise ValueError("Положите оба файла *.example.txt рядом с программой.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Пример", str(exc))
            return
        for box, value in ((self.text, post), (self.groups, groups)):
            box.delete("1.0", "end")
            box.insert("1.0", value.strip())
        self.photo.set("")
        self.status.set("Пример загружен · нажмите «Предпросмотр»")

    def history(self):
        path = HOME / "history.sqlite"
        rows = []
        if path.is_file():
            try:
                with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    rows = db.execute("SELECT created, gid, status FROM posts "
                                      "ORDER BY created DESC, rowid DESC LIMIT 100").fetchall()
            except sqlite3.Error as exc:
                messagebox.showerror("История", str(exc))
                return
        if not rows:
            messagebox.showinfo("История", "Сохранённых попыток публикации пока нет.")
            return
        window = tk.Toplevel(self.root)
        window.title("Последние 100 попыток · время UTC")
        view = ScrolledText(window, width=88, height=18, padx=12, pady=12)
        view.pack(fill="both", expand=True)
        for date, gid, result in rows:
            if result == "pending":
                result = "Проверьте стену и предложенные записи вручную"
            view.insert("end", f"{date}   club{gid}   {result}\n")
        view.configure(state="disabled")

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("Фото", "*.jpg *.jpeg *.png *.gif *.webp")])
        if path:
            self.photo.set(path)

    def close(self):
        if self.busy:
            messagebox.showinfo("VK Post", "Дождитесь окончания операции.")
        else:
            self.root.destroy()

    def start(self, mode):
        if self.busy:
            return
        text = self.text.get("1.0", "end-1c")
        groups = self.groups.get("1.0", "end-1c")
        demo = text.strip().startswith("[ДЕМО]") or "[ДЕМО]" in groups
        if demo and mode:
            messagebox.showwarning("Пример", "Замените демонстрационные текст и список групп.")
            return
        try:
            if mode != "save":
                keys = vk_post.parse_groups(groups)
                if not 1 <= len(text.strip()) <= 15800:
                    raise ValueError("Введите от 1 до 15 800 символов.")
            if demo:
                if self.photo.get():
                    vk_post.image(Path(self.photo.get()))
                self.log.configure(state="normal")
                self.log.delete("1.0", "end")
                self.log.insert("end", f"{text.strip()}\n\nПредпросмотр без отправки: {', '.join(keys)}")
                self.log.configure(state="disabled")
                self.status.set("Демо · черновик на диске не изменён")
                return
            for name, value in [("post.txt", text), ("groups.txt", groups),
                                ("image.path", self.photo.get())]:
                (HOME / name).write_text(value, encoding="utf-8")
            self.status.set("Сохранено")
            if mode == "save":
                return

        except (ValueError, OSError) as exc:
            messagebox.showerror("Проверьте данные", str(exc))
            return
        token = self.token.get().strip()
        if mode and not token:
            messagebox.showwarning("VK Post", "Введите пользовательский токен VK.")
            return
        args = [str(HOME / "groups.txt"), "--text-file", str(HOME / "post.txt")]
        args += ["--image", self.photo.get()] if self.photo.get() else ["--no-image"]
        if mode:
            args.append(mode)
        if mode == "--publish":
            info = f"Отправить объявление? До {min(35, len(keys))} групп.\n"
            info += self.photo.get() or "Без фотографии"
            if self.personal.get():
                args.append("--allow-personal")
                info += "\nРазрешена публикация от вашего личного аккаунта."
            if not messagebox.askyesno("Подтверждение", info, default="no"):
                return
        self.busy = True
        self.status.set("Выполняется…")
        for button in [*self.buttons, self.demo]:
            button.state(["disabled"])
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        threading.Thread(target=execute, args=(args, token, self.output), daemon=True).start()
        self.poll()

    def poll(self):
        while not self.output.empty():
            item = self.output.get()
            if item is None:
                self.busy = False
                self.status.set("Операция завершена")
                self.log.configure(state="disabled")
                for button in [*self.buttons, self.demo]:
                    button.state(["!disabled"])
                return
            self.log.configure(state="normal")
            self.log.insert("end", item)
            self.log.configure(state="disabled")
            self.log.see("end")
        self.root.after(80, self.poll)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        Window(root)
        root.mainloop()
    except (OSError, UnicodeError) as error:
        messagebox.showerror("VK Post", str(error))
