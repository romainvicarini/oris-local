import {useCallback,useEffect,useState} from "react";
import {api,post} from "../data/console";

type Kind="camera"|"microphone"|"sortie";
type Selected=Record<Kind,string>;
type Devices={selection:Selected;choix:Record<Kind,string[]>;auto:string};
const labels:Record<Kind,string>={camera:"Caméra pour les gestes",microphone:"Microphone d’entrée",sortie:"Sortie audio"};

export function DevicesPanel(){
  const [data,setData]=useState<Devices>(),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  const refresh=useCallback(async()=>{
    setBusy(true);
    try{setData(await api<Devices>("peripheriques"));setError("");}
    catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  },[]);
  useEffect(()=>{void refresh();},[refresh]);
  async function select(type:Kind,nom:string){
    setBusy(true);
    try{
      const selection=await api<Selected>("peripheriques",{...post({type,nom}),method:"PUT"});
      setData(d=>d&&({...d,selection}));setError("");
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="card"><h2>Caméra et audio</h2>
    {data&&(Object.keys(labels) as Kind[]).map(k=><label className="pref-device" key={k}>{labels[k]}
      <select disabled={busy} value={data.selection[k]} onChange={e=>void select(k,e.target.value)}>
      {[...new Set([data.auto,...data.choix[k],data.selection[k]])].map(s=><option key={s} value={s}>{s}{s!==data.auto&&!data.choix[k].includes(s)?" (débranché)":""}</option>)}
      </select></label>)}
    <button className="outline" disabled={busy} onClick={()=>void refresh()}>{busy?"Recherche en cours…":"Actualiser les périphériques"}</button>
    {error&&<p role="alert">{error}</p>}
  </section>;
}
