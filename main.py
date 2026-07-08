import tkinter as tk

root = tk.Tk()

root.title("Dark Window Test")

root.geometry("500x300")

root.configure(bg="#0f1014")

label = tk.Label(

    root,

    text="Hallo Dark UI",

    bg="#0f1014",

    fg="#f3f4f6",

    font=("Arial", 20)

)

label.pack(expand=True)

root.mainloop()