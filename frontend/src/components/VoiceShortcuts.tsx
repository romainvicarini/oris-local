import {useEffect,useState} from "react";
import {Mic,Pencil,Trash2} from "lucide-react";
import {api,live,post} from "../data/console";

type Shortcut={id:number;phrase:string;action:string};
type Library={actions:string[];signes:Shortcut[]};

export function VoiceShortcuts(){
  const [library,setLibrary]=useState<Library>({actions:["Briefing","Météo","Heure","Agenda"],signes:[]});
  const [phrase,setPhrase]=useState(""),[action,setAction]=useState("Briefing"),[id,setId]=useState<number>(),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  useEffect(()=>{if(live) void api<Library>("raccourcis-voix").then(setLibrary).catch(e=>setError(e.message));},[]);
  function clear(){setPhrase("");setId(undefined);}
  async function save(remove?:number){
    setBusy(true);setError("");
    try{
      if(live){
        setLibrary(await api<Library>(remove===undefined?"raccourcis-voix":"raccourcis-voix/"+remove,
          remove===undefined?post({phrase,action,id}):{method:"DELETE"}));
      }else{
        const items=library.signes.filter(s=>s.id!==(remove??id));
        if(remove===undefined)items.push({id:id??Date.now(),phrase,action});
        setLibrary({...library,signes:items});
      }
      clear();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="card voice-shortcuts"><h2>Raccourcis vocaux</h2>
    <form onSubmit={e=>{e.preventDefault();void save();}}>
      <label>Quand je dis<input required minLength={2} maxLength={100} value={phrase} onChange={e=>setPhrase(e.target.value)} placeholder="Par exemple : ma journée"/></label>
      <label>ORIS lance<select value={action} onChange={e=>setAction(e.target.value)}>{library.actions.map(a=><option key={a}>{a}</option>)}</select></label>
      <button className="primary" disabled={busy}>{id===undefined?"Ajouter":"Enregistrer"}</button>
      {id!==undefined&&<button type="button" onClick={clear}>Annuler</button>}
    </form>
    {error&&<p role="alert">{error}</p>}
    <div className="library-grid">{library.signes.map(s=><article className="library-card shortcut-row" key={s.id}><Mic/><h3>« {s.phrase} »</h3><p>Action · {s.action}</p><footer><button onClick={()=>{setPhrase(s.phrase);setAction(s.action);setId(s.id);}}><Pencil/>Modifier</button><button disabled={busy} onClick={()=>void save(s.id)}><Trash2/>Supprimer</button></footer></article>)}</div>
  </section>;
}
