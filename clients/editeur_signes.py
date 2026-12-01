"""Éditeur local, animé sur le même fil que la capture caméra."""
import time
import tkinter as tk
from tkinter import ttk, messagebox
from signes import ACTIONS, signature


class Editeur:
    def __init__(self, signes):
        self.signes = signes
        self.root = tk.Tk()
        self.root.title("ORIS · Mes signes")
        self.root.protocol("WM_DELETE_WINDOW", self.fermer)
        pane = ttk.Frame(self.root,padding=18)
        pane.pack(fill="both",expand=True)
        self.choix = ttk.Combobox(pane,state="readonly",width=42)
        self.choix.pack(fill="x")
        self.choix.bind("<<ComboboxSelected>>",lambda _: self.charger())
        ttk.Label(pane,text="Nom du signe").pack(anchor="w",pady=(10,0))
        self.nom = ttk.Entry(pane)
        self.nom.pack(fill="x")
        ttk.Label(pane,text="Action").pack(anchor="w",pady=(10,0))
        self.action = ttk.Combobox(pane,values=list(ACTIONS.values()),state="readonly")
        self.action.pack(fill="x")
        ttk.Label(pane,text="À chaque prise, tu as une seconde pour te préparer, puis une seconde\npour faire le signe. Les commandes sont suspendues dans cet éditeur.").pack(pady=10)
        self.etat = ttk.Label(pane)
        self.etat.pack()
        ttk.Button(pane,text="Capturer une répétition",command=self.capturer).pack(fill="x")
        ttk.Button(pane,text="Recommencer les dix prises",command=self.recommencer).pack(fill="x")
        ttk.Button(pane,text="Enregistrer",command=self.sauver).pack(fill="x",pady=6)
        ttk.Button(pane,text="Supprimer le signe",command=self.supprimer).pack(fill="x")
        ttk.Button(pane,text="Revenir au pilotage",command=self.fermer).pack(fill="x")
        self.actualiser()

    def actualiser(self):
        self.choix["values"] = ["Créer un signe", *self.signes.items]
        self.choix.current(0)
        self.charger()

    def charger(self):
        self.ancien = self.choix.get() if self.choix.current()>0 else None
        item = self.signes.items.get(self.ancien,{})
        self.nom.delete(0,"end")
        self.nom.insert(0,self.ancien or "")
        self.action.set(ACTIONS[item.get("action","suivante")])
        self.exemples = list(item.get("exemples",[]))
        self.depart = None
        self.compteur()

    def compteur(self):
        self.etat.config(text=f"{len(self.exemples)} / 10 répétitions")

    def recommencer(self):
        self.exemples = []
        self.depart = None
        self.compteur()

    def capturer(self):
        if self.depart is None and len(self.exemples)<10:
            self.depart = time.monotonic()+1
            self.frames = []

    def sauver(self):
        name = self.nom.get().strip()
        if not name or len(self.exemples)!=10:
            self.etat.config(text="Donne un nom et capture dix répétitions.")
            return
        action = next(k for k,v in ACTIONS.items() if v==self.action.get())
        try:
            self.signes.save(self.ancien,name,action,self.exemples)
        except (ValueError,OSError) as exc:
            self.etat.config(text=str(exc))
            return
        self.actualiser()
        self.choix.current(list(self.signes.items).index(name)+1)
        self.charger()
        self.etat.config(text="Signe enregistré · 10 / 10")

    def supprimer(self):
        if self.ancien and messagebox.askyesno("ORIS",f"Supprimer « {self.ancien} » ?"):
            self.signes.save(self.ancien,None,None,None)
            self.actualiser()

    def fermer(self):
        self.root.destroy()
        self.root = None

    def voir(self,points,pose,now):
        self.root.update()
        if not self.root or self.depart is None:
            return
        t = now-self.depart
        if t < 0:
            self.etat.config(text="Prépare ton signe…")
        elif t < 1:
            if not points:
                self.depart = None
                self.etat.config(text="Main perdue · reprends cette répétition.")
                return
            self.frames.append((pose,points[0][:2]))
            self.etat.config(text="Fais ton signe maintenant")
        else:
            self.depart = None
            if len(self.frames)>=6:
                self.exemples.append(signature(self.frames).tolist())
                self.compteur()
            else:
                self.etat.config(text="Trop peu d’images · réessaie.")
