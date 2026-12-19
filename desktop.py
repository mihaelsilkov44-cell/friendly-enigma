"""Оконный интерфейс VK Post."""
import contextlib
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import vk_post

HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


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
        root.minsize(630, 510)
        root.geometry("840x700")
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=3)
        panel.columnconfigure(1, weight=2)
        panel.rowconfigure(2, weight=3)
        panel.rowconfigure(7, weight=2)
        ttk.Label(panel, text="VK Post", font=("Segoe UI", 20, "bold")).grid(sticky="w")
        self.status = tk.StringVar(value="Начните с предпросмотра")
        ttk.Label(panel, textvariable=self.status).grid(row=0, column=1, sticky="e")

        def editor(col, label, content):
            ttk.Label(panel, text=label).grid(row=1, column=col, sticky="w", pady=8)
            box = ScrolledText(panel, width=25, height=9, wrap="word", undo=True,
                               padx=9, pady=9, font=("Segoe UI", 11))
            box.grid(row=2, column=col, sticky="nsew", padx=(0, 6))
            box.insert("1.0", content)
            return box

        self.text = editor(0, "Текст объявления", read("post.txt", read("post.example.txt")))
        self.groups = editor(1, "Группы · одна ссылка на строку", read("groups.txt"))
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
        ttk.Label(auth, text="Токен VK").pack(side="left")
        ttk.Checkbutton(auth, text="При отказе 214 отправить от себя",
                        variable=self.personal).pack(side="right")
        ttk.Entry(auth, textvariable=self.token, show="*").pack(fill="x", padx=8)
        bar = line(5)
        self.buttons = []
        for label, mode in [("Сохранить", "save"), ("Предпросмотр", ""),
                            ("Проверить группы", "--check"), ("Опубликовать…", "--publish")]:
            button = ttk.Button(bar, text=label, command=lambda m=mode: self.start(m))
            button.pack(side="left", expand=True, fill="x", padx=2)
            self.buttons.append(button)
        ttk.Label(panel, text="Результат").grid(row=6, sticky="w", pady=4)
        self.log = ScrolledText(panel, height=7, wrap="word", state="disabled")
        self.log.grid(row=7, columnspan=2, sticky="nsew")
        self.output = Output()
        self.busy = False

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
        try:
            for name, value in [("post.txt", self.text.get("1.0", "end-1c")),
                                ("groups.txt", self.groups.get("1.0", "end-1c")),
                                ("image.path", self.photo.get())]:
                (HOME / name).write_text(value, encoding="utf-8")
            self.status.set("Сохранено")
            if mode == "save":
                return
            keys = vk_post.groups(HOME / "groups.txt")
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
        for button in self.buttons:
            button.state(["disabled"])
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        threading.Thread(target=execute, args=(args, token, self.output), daemon=True).start()
        self.poll()

    def poll(self):
        while not self.output.empty():
            item = self.output.get()
            if item is None:
                self.busy = False
                self.status.set("Операция завершена")
                self.log.configure(state="disabled")
                for button in self.buttons:
                    button.state(["!disabled"])
                return
            self.log.insert("end", item)
            self.log.see("end")
        self.root.after(80, self.poll)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        Window(root)
        root.mainloop()
    except (OSError, UnicodeError) as error:
        messagebox.showerror("VK Post", str(error))
