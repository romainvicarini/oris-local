import {useEffect,useState} from "react";
import {Hand, Brain, Pencil, Trash2} from "lucide-react";
import {api,live,post} from "../data/console";
import {Switch} from "./Preferences";
import {HandPlayer,SIGNATURE_SUIVI_DOIGT,amplitude,type Signature} from "./HandPlayer";

// Ce que fait chaque action, en une phrase : c'est le texte du tuto sous l'animation du geste.
const CONSIGNE:Record<string,string>={suivante:"Passe à l’application suivante.",precedente:"Revient à l’application précédente.",haut:"Fait défiler vers le haut.",bas:"Fait défiler vers le bas.",lecture:"Lance ou met en pause la musique.",pointer:"Déplace la souris avec ta main.",clic:"Fait un clic gauche.",glisser:"Garde le geste pour maintenir le clic et déplacer.",parler:"Garde le geste pour parler à ORIS, relâche pour finir.",fenetre_gauche:"Place la fenêtre à gauche.",fenetre_droite:"Place la fenêtre à droite.",fenetre_haut:"Place la fenêtre en haut.",fenetre_bas:"Place la fenêtre en bas."};
const comment=(sig?:Signature)=>!sig?.length?"":amplitude(sig)<.04?"Garde la main immobile environ une seconde.":"Fais ce mouvement d’un geste fluide, en une seconde.";

type Sign={nom:string;action:string;prises:number;apercu?:Signature};
type Builtin={id:string;nom:string;description:string;actif:boolean};
type Signs={actions:Record<string,string>;signes:Sign[];integres:Builtin[]};
const initial:Signs={actions:{suivante:"Application suivante",precedente:"Application précédente",haut:"Défiler vers le haut",bas:"Défiler vers le bas",lecture:"Lecture / pause"},signes:[],integres:[]};
// Brouillon gardé le temps de la session : si la page se recharge à 9 / 10, les prises déjà faites ne sont pas perdues.
const BROUILLON="oris.signe.brouillon";
type Brouillon={draft:Sign|null;old:string|null;samples:number[][][]|null};
function brouillon():Brouillon{
  try{const v=JSON.parse(sessionStorage.getItem(BROUILLON)||"null");if(v?.draft)return v;}catch{/* stockage indisponible */}
  return {draft:null,old:null,samples:null};
}

export function GestureLibrary({camera}:{camera:boolean}){
  const [data,setData]=useState(initial),[start]=useState(brouillon),[draft,setDraft]=useState<Sign|null>(start.draft);
  const [old,setOld]=useState<string|null>(start.old),[samples,setSamples]=useState<number[][][]|null>(start.samples);
  const [busy,setBusy]=useState(false),[status,setStatus]=useState(start.draft?"Brouillon retrouvé : tes répétitions sont conservées.":"");
  useEffect(()=>{if(live) void api<Signs>("signes").then(setData).catch(e=>setStatus(e.message));},[]);
  useEffect(()=>{
    try{if(draft)sessionStorage.setItem(BROUILLON,JSON.stringify({draft,old,samples}));else sessionStorage.removeItem(BROUILLON);}catch{/* stockage indisponible */}
  },[draft,old,samples]);
  async function integre(b:Builtin){
    setBusy(true);
    try{setData(await api<Signs>("suivi-doigt",post({actif:!b.actif})));setStatus("");}
    catch(e){setStatus((e as Error).message);}finally{setBusy(false);}
  }
  function edit(s?:Sign){setOld(s?.nom??null);setDraft(s??{nom:"",action:"suivante",prises:0});setSamples(s?null:[]);setStatus("");}
  async function capture(){
    setBusy(true);setStatus("Prépare ta main…");
    const timer=window.setTimeout(()=>setStatus("Fais ton signe maintenant"),1000);
    try{
      const r=await api<{exemple:number[][]}>("signes/capture",post());
      setSamples(v=>[...(v??[]),r.exemple]);setStatus("Répétition enregistrée.");
    }catch(e){setStatus((e as Error).message);}finally{clearTimeout(timer);setBusy(false);}
  }
  async function save(){
    if(!draft)return;
    if(!draft.nom.trim()){setStatus("Donne un nom au signe avant d’enregistrer.");return;}
    setBusy(true);
    try{
      setData(await api<Signs>("signes",post({nom:draft.nom,action:draft.action,ancien:old,exemples:samples})));
      setDraft(null);setStatus("Signe enregistré.");
    }catch(e){setStatus((e as Error).message);}finally{setBusy(false);}
  }
  async function remove(s:Sign){
    if(!window.confirm("Supprimer le signe « "+s.nom+" » ?"))return;
    try{setData(await api<Signs>("signes?nom="+encodeURIComponent(s.nom),{method:"DELETE"}));setStatus("");}
    catch(e){setStatus((e as Error).message);}
  }
  const vue:Signature|undefined=samples?.length?samples[samples.length-1]:data.signes.find(x=>x.nom===old)?.apercu;
  return <section className="library-panel"><header><h2>Mes signes de main</h2><button className="primary" disabled={busy} onClick={()=>edit()}>Créer un signe</button></header>
    <ol className="geste-etapes"><li><b>1</b><span>Active la caméra et montre ta main.</span></li><li><b>2</b><span>Fais le geste et garde-le environ une seconde.</span></li><li><b>3</b><span>ORIS fait l’action tout seul.</span></li></ol>
    {draft&&<form className="card library-editor" onSubmit={e=>{e.preventDefault();void save();}}>
      <h3>{old?"Modifier le signe":"Nouveau signe"}</h3><label>Nom du signe<input maxLength={80} value={draft.nom} onChange={e=>setDraft({...draft,nom:e.target.value})}/></label>
      <label>Action<select value={draft.action} onChange={e=>setDraft({...draft,action:e.target.value})}>{Object.entries(data.actions).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
      <div className="capture-step">{vue&&<div className="capture-vue"><HandPlayer signature={vue} label="Aperçu animé du geste"/><small>{samples?.length?"Ta dernière répétition : c’est ce que la caméra a vu.":"Le geste actuellement enregistré."}</small></div>}
      <strong>{samples?.length??10} / 10 répétitions</strong><progress max={10} value={samples?.length??10}/>
      {samples===null||samples.length===10?<button type="button" onClick={()=>setSamples([])}>Recommencer les dix prises</button>:<button className="outline" type="button" disabled={busy||!camera||!live} onClick={capture}>Capturer une répétition</button>}
      <small>{camera?"Une seconde pour te préparer, une seconde pour faire le geste. Refais-le dix fois, toujours de la même façon.":"Active la caméra pour enregistrer tes répétitions."}</small></div>
      <div><button className="primary" disabled={busy||!live||(samples!==null&&samples.length!==10)}>Enregistrer</button> <button type="button" disabled={busy} onClick={()=>setDraft(null)}>Annuler</button></div>
    </form>}
    <p role="status">{status}</p>
    <div className="library-grid">
      {(data.integres??[]).map(b=><article className="library-card geste-card" key={b.id}>
        <HandPlayer signature={SIGNATURE_SUIVI_DOIGT} label={`Geste « ${b.nom} » en animation`}/>
        <h3>{b.nom}</h3><p className="geste-regle"><span>Tu fais ce geste</span><b aria-hidden="true">→</b><span>ORIS : <strong>le pointeur suit ton doigt</strong></span></p>
        <small>{b.description} Bouge ton doigt lentement : le pointeur te suit. Geste intégré, rien à enregistrer.</small>
        <footer><Switch label={b.nom} on={b.actif} disabled={busy||!live} change={()=>void integre(b)}/></footer></article>)}
      {data.signes.map(s=><article className="library-card geste-card" key={s.nom}>
        {s.apercu?<HandPlayer signature={s.apercu} label={`Geste « ${s.nom} » en animation`}/>:<Hand/>}
        <h3>{s.nom}</h3><p className="geste-regle"><span>Tu fais ce geste</span><b aria-hidden="true">→</b><span>ORIS : <strong>{data.actions[s.action]??s.action}</strong></span></p>
        <small>{[CONSIGNE[s.action],comment(s.apercu)].filter(Boolean).join(" ")}</small>
        <footer><button disabled={busy} onClick={()=>edit(s)}><Pencil/>Modifier</button><button disabled={busy} onClick={()=>void remove(s)}><Trash2/>Supprimer</button></footer></article>)}
    </div>
    {!draft&&!data.signes.length&&<p>Aucun signe personnalisé enregistré.</p>}
  </section>;
}

type Memory={id:number;categorie:string;contenu:string};
const categories:Record<string,string>={instruction:"Comportement",preference:"Préférence",personnel:"Personnel",projet:"Projet",habitude:"Habitude"};
export function MemoryLibrary(){
  const [items,set]=useState<Memory[]>([]),[text,write]=useState(""),[cat,category]=useState("instruction"),[id,select]=useState<number>(),[error,notice]=useState(""),[busy,lock]=useState(false);
  const refresh=()=>api<Memory[]>("memoire").then(set);
  useEffect(()=>{if(live)void refresh().catch(e=>notice(e.message));},[]);
  function clear(){write("");select(undefined);category("instruction");}
  async function save(){
    lock(true);
    try{
      if(live){await api(id?"memoire/"+id:"memoire",{...post({contenu:text.trim(),categorie:cat}),method:id?"PUT":"POST"});await refresh();}
      else set([...items.filter(m=>m.id!==id),{id:id??Date.now(),contenu:text.trim(),categorie:cat}]);
      clear();notice("");
    }catch(e){notice((e as Error).message);}finally{lock(false);}
  }
  async function remove(m:Memory){
    if(!window.confirm("Supprimer cette mémoire ?"))return;
    try{if(live)await api("memoire/"+m.id,{method:"DELETE"});set(items.filter(x=>x.id!==m.id));if(id===m.id)clear();}
    catch(e){notice((e as Error).message);}
  }
  return <section className="library-panel"><form className="card library-editor" onSubmit={e=>{e.preventDefault();void save();}}>
    <h2>{id?"Modifier la mémoire":"Ajouter une mémoire"}</h2>
    <label>Catégorie<select value={cat} onChange={e=>category(e.target.value)}>{Object.entries(categories).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
    <label>Ce qu’ORIS doit retenir<textarea required maxLength={3000} value={text} onChange={e=>write(e.target.value)} placeholder="Par exemple : demande-moi avant de changer le sens d’un geste."/></label>
    <div><button className="primary" disabled={busy||!text.trim()}>Enregistrer</button> {id&&<button type="button" onClick={clear}>Annuler</button>}</div></form>
    {error&&<p role="alert">{error}</p>}<div className="library-grid">{items.map(m=><article className="library-card" key={m.id}><Brain/><h3>{categories[m.categorie]??m.categorie}</h3><p>{m.contenu}</p><footer><button onClick={()=>{select(m.id);category(m.categorie);write(m.contenu);window.scrollTo(0,0);}}><Pencil/>Modifier</button><button onClick={()=>void remove(m)}><Trash2/>Supprimer</button></footer></article>)}</div>
  </section>;
}
