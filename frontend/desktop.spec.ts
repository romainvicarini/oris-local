import { test, expect } from "@playwright/test";
test("Cibles de la console et mouvement réduit", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto("/");
  const mic = page.getByRole("button", { name: "Commencer la dictée" });
  await expect(mic).toBeVisible();
  const bounds = await mic.boundingBox();
  expect(bounds?.width).toBeGreaterThanOrEqual(44);
  expect(bounds?.height).toBeGreaterThanOrEqual(44);
  await expect(mic).toHaveCSS("animation-name", "none");
  await expect(mic).toHaveCSS("transition-duration", "1e-05s");
  expect(await page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(390);
});
test("Parcours du tableau de bord et du centre de contrôle", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "En veille" })).toBeVisible();
  await page
    .getByRole("button", { name: "Activer la caméra", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Désactiver la caméra", exact: true }),
  ).toBeVisible();
  await page.getByRole("checkbox", { name: "Relire la proposition" }).check();
  await expect(page.getByText("2 sur 3")).toBeVisible();
  await page
    .getByRole("button", { name: "Activer le micro", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "À l’écoute" })).toBeVisible();
  await page.getByRole("button", { name: "Commencer la dictée" }).click();
  await page.getByRole("button", { name: "Terminer la dictée" }).click();
  await page.getByRole("button", { name: "Envoyer", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Exécution en cours" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Ce qu’ORIS fait" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "À l’écoute" })).toBeVisible({
    timeout: 8000,
  });
  await page
    .getByRole("button", { name: "Centre de contrôle", exact: true })
    .click();
  await expect(page.locator(".module-node")).toHaveCount(8);
  await page
    .locator(".module-node")
    .filter({ hasText: "Conversation" })
    .click();
  await page.getByRole("button", { name: "Ouvrir", exact: true }).click();
  await expect(page.locator(".bubble")).toHaveCount(2);
  await expect(page.locator(".bubble").last()).toContainText(
    "Brouillon préparé",
  );
  await page.getByRole("button", { name: "Accueil ORIS" }).click();
  for (const width of [1920, 1440, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBeTruthy();
  }
  expect(errors).toEqual([]);
});
test("Session locale, confirmation exacte et réponse chaînée", async ({
  page,
}) => {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.slice(5);
    const response: Record<string, unknown> = {
      etat: { gestes: false, mode: { discret: false } },
      presence: { coupe: true, ecoute: false },
      chat: {
        texte: "Validez le brouillon.",
        donnees: {
          confirmation: {
            id: 5,
            apercu: "Destinataire : Clara — Objet : Revue",
          },
        },
      },
      "confirmations/5/confirmer": { texte: "Action confirmée." },
    };
    await route.fulfill({ json: response[path] ?? [] });
  });
  await page.route("**/", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      body: (await response.text()).replace(
        "<head>",
        '<head><meta name="oris-service" content="local">',
      ),
    });
  });
  await page.goto("/");
  await page
    .getByRole("textbox", { name: "Message à ORIS" })
    .fill("Prépare un mail");
  await page.getByRole("button", { name: "Envoyer", exact: true }).click();
  await expect(page.locator(".bubble pre")).toHaveText(
    "Destinataire : Clara — Objet : Revue",
  );
  await page.getByRole("button", { name: "Confirmer", exact: true }).click();
  await expect(page.locator(".bubble").last()).toContainText(
    "Action confirmée.",
  );
  await expect(
    page.getByRole("button", { name: "Confirmer", exact: true }),
  ).toHaveCount(0);
});
test("Module épinglé, raccourcis et secondes sur l’accueil", async ({page})=>{
  await page.goto("/");
  const home=page.locator(".home-center");
  const task=page.locator(".right [draggable=true]").filter({has:page.getByRole("heading",{name:"Tâches",exact:true})});
  await task.dragTo(home);
  await expect(home.getByRole("button",{name:"Revenir au noyau"})).toBeVisible();
  await page.reload();
  await expect(home.locator("header").first()).toContainText("Tâches");
  await home.getByRole("button",{name:"Revenir au noyau"}).click();
  const time=page.locator(".date b");
  const before=await time.innerText();
  await expect(time).toHaveText(/^\d\d:\d\d:\d\d$/);
  await expect(time).not.toHaveText(before);
  await home.getByRole("button",{name:"Raccourcis vocaux"}).click();
  await page.getByLabel("Quand je dis").fill("mon matin");
  await page.getByRole("button",{name:"Ajouter",exact:true}).click();
  await expect(page.locator(".shortcut-row")).toContainText("mon matin");
});
test("Éditeur de gestes intégré, dix prises et réglages",async({page})=>{
  const actions={lecture:"Lecture / pause"};
  let signes:{nom:string;action:string;prises:number}[]=[];
  let captures=0;
  await page.route("**/api/**",async route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    if(path.endsWith("/signes/capture")){captures++;await route.fulfill({json:{exemple:[[0]]}});return;}
    if(path.endsWith("/signes")){
      if(req.method()==="POST"){const s=req.postDataJSON();signes=[{nom:s.nom,action:s.action,prises:s.exemples?.length??10}];}
      await route.fulfill({json:{actions,signes}});return;
    }
    const mock:Record<string,unknown>={"/api/etat":{gestes:true,mode:{discret:true},ecoute_raccourci:{active:true}},"/api/presence":{coupe:true,ecoute:false},"/api/peripheriques":{auto:"Automatique",choix:{camera:["Logitech Webcam C930e"],microphone:["Micro"],sortie:["Casque"]},selection:{camera:"Logitech Webcam C930e",microphone:"Automatique",sortie:"Automatique"}},"/api/preferences":[{cle:"briefing.actif",groupe:"Organisation",label:"Briefing quotidien",type:"bool",valeur:false,options:null}]};
    await route.fulfill({json:mock[path]??[]});
  });
  await page.route("**/",async route=>{const r=await route.fetch();await route.fulfill({response:r,body:(await r.text()).replace("<head>",'<head><meta name="oris-service" content="local">')});});
  await page.goto("/#Vision");
  const summary = page.getByText("Gestes et raccourcis", { exact: true });
  const disclosure = page.locator("details").filter({ has: summary });
  await summary.click();
  await expect(disclosure).toHaveAttribute("open", "");
  await summary.click();
  await expect(disclosure).not.toHaveAttribute("open", "");
  await page.getByRole("button",{name:"Créer un signe"}).click();
  await page.getByLabel("Nom du signe").fill("Musique");
  await page.getByRole("combobox",{name:"Action",exact:true}).selectOption("lecture");
  for(let i=0;i<10;i++){await page.getByRole("button",{name:"Capturer une répétition"}).click();await expect(page.locator("progress")).toHaveAttribute("value",String(i+1));}
  await page.getByRole("button",{name:"Enregistrer",exact:true}).click();
  await expect(page.locator(".library-card")).toContainText("Musique");
  expect(captures).toBe(10);
  await page.goto("/#Param%C3%A8tres");
  await expect(page.getByRole("combobox",{name:"Caméra pour les gestes"})).toHaveValue("Logitech Webcam C930e");
  await expect(page.getByRole("switch",{name:"Briefing quotidien"})).not.toBeChecked();
  await expect(page.getByRole("switch",{name:"Raccourci clavier pour parler"})).toBeChecked();
});
test("Photo collée : aperçu, question et envoi de l’image",async({page})=>{
 await page.route("**/",async route=>{const r=await route.fetch();await route.fulfill({response:r,body:(await r.text()).replace("<head>",'<head><meta name="oris-service" content="local">')});});
 let body="";
 await page.route("**/api/**",async route=>{
   if(route.request().url().endsWith("/api/chat/image")){
     body=route.request().postData()??"";
     await route.fulfill({json:{texte:"Une étoile jaune."}});return;
   }
   await route.fulfill({json:[]});
 });
 await page.goto("/");
 await page.evaluate(()=>{
   const dt=new DataTransfer();
   dt.items.add(new File([new Uint8Array([1,2,3])],"capture.png",{type:"image/png"}));
   window.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt,cancelable:true}));
 });
 await expect(page.getByRole("button",{name:"Retirer la pièce jointe"})).toBeVisible();
 await page.getByLabel("Message à ORIS").fill("Que vois-tu ?");
 await page.getByRole("button",{name:"Envoyer",exact:true}).click();
 await expect(page.locator(".bubble").last()).toContainText("Une étoile jaune");
 expect(body).toContain('filename="capture.png"');
 expect(body).toContain("Que vois-tu ?");
});
test("Alt+V colle une photo sans envoyer le message",async({page})=>{
  await page.goto("/");
  await page.evaluate(()=>{
    const item=new ClipboardItem({"image/png":new Blob(["photo"],{type:"image/png"})});
    Object.defineProperty(navigator.clipboard,"read",{value:async()=>[item]});
  });
  await page.getByLabel("Message à ORIS").focus();
  await page.keyboard.press("Alt+v");
  await expect(page.locator(".file-chip")).toContainText("Photo collée.png");
  await expect(page.getByRole("button",{name:"Envoyer",exact:true})).toBeEnabled();
});
test("Échange du noyau avec la météo et la vision",async({page})=>{
 const line={date:"2026-11-26",ciel:"couvert",temp:8,max:12,pluie:20,vent:5};
 await page.route("**/api/meteo/detail*",r=>r.fulfill({json:{ville:"Lille",jours:[line],heures:[{...line,date:line.date+"T09:00"}]}}));
 await page.route("**/api/meteo/villes*",r=>r.fulfill({json:[{nom:"Tokyo, Japon",lat:35,lon:139}]}));
 await page.goto("/");
 const left=page.locator("aside.left"),center=page.locator(".home-center");
 const lens=await left.locator(".lens").boundingBox(),stage=await left.locator(".lens-stage").boundingBox();
 expect(Math.abs(lens!.y+lens!.height/2-stage!.y-stage!.height/2)).toBeLessThan(2);
 await left.getByRole("button",{name:"Ouvrir Météo"}).click();
 await expect(left.getByRole("button",{name:"Remettre le noyau au centre"})).toBeVisible();
 await expect(center.getByText("09:00")).toBeVisible();
 await center.getByRole("button",{name:"7 jours"}).click();
 await center.getByLabel("Ville",{exact:true}).fill("Tokyo");
 await center.getByRole("button",{name:"Rechercher"}).click();
 await center.getByRole("button",{name:"Tokyo, Japon"}).click();
 await expect(center.getByRole("heading",{name:"Tokyo, Japon"})).toBeVisible();
 await left.locator("[draggable=true]").filter({has:page.getByRole("button",{name:"Ouvrir Vision"})}).dragTo(center);
 await expect(center.locator(".expanded-vision")).toBeVisible();
 await expect(left.getByRole("button",{name:"Ouvrir Météo"})).toBeVisible();
 await expect(center.getByText("Créer ou modifier mes signes",{exact:true})).toBeVisible();
 await left.getByRole("button",{name:"Remettre le noyau au centre"}).click();
 await expect(center.getByRole("heading",{name:"Noyau ORIS"})).toBeVisible();
 await expect(left.getByText("Gestes et raccourcis",{exact:true})).toHaveCount(0);
});
