import {useEffect,useRef,useState} from "react";
import {Pause,Play} from "lucide-react";

/** Une signature = 8 instants de 62 valeurs : 20 repères (x,y,z) relatifs au poignet, en largeurs de paume,
 *  puis le déplacement du poignet ×4 (fraction de l'image). C'est ce que la caméra enregistre : aucune vidéo n'est conservée. */
export type Signature=number[][];
const DOIGTS=[[0,1,2,3,4],[0,5,6,7,8],[5,9,10,11,12],[9,13,14,15,16],[13,17,18,19,20],[17,0]];
const DEPLACEMENT=8;      // fraction d'image → largeurs de paume (une paume fait environ 12 % de l'image)
const MOUVEMENT=2600,PAUSE=900;   // la seconde de geste est ralentie pour qu'on puisse le lire

const reperes=(l:number[])=>{const p=[[0,0]];for(let i=0;i<20;i++)p.push([l[i*3],l[i*3+1]]);return p;};

/** Main à l'instant t (0 à 1), en miroir comme dans la console, décalée du déplacement du poignet. */
function main(sig:Signature,t:number):number[][]{
  const f=Math.min(sig.length-1,Math.max(0,t)*(sig.length-1)),i=Math.min(sig.length-2,Math.floor(f)),k=f-i;
  const l=sig[i].map((v,j)=>v+(sig[i+1][j]-v)*k);
  const dx=-(l[60]/4)*DEPLACEMENT,dy=(l[61]/4)*DEPLACEMENT;
  return reperes(l).map(([x,y])=>[-x+dx,y+dy]);
}

/** Amplitude du déplacement du poignet pendant le geste (fraction de l'image) : sert à écrire « garde la main immobile » ou « bouge ». */
export function amplitude(sig:Signature):number{
  return sig.length?Math.max(...sig.map(l=>Math.hypot(l[60],l[61])/4)):0;
}

function dessiner(canvas:HTMLCanvasElement,sig:Signature,t:number){
  const dpr=window.devicePixelRatio||1,w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w||!h)return;
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
  const c=canvas.getContext("2d");if(!c)return;
  c.setTransform(dpr,0,0,dpr,0,0);c.clearRect(0,0,w,h);
  // Cadrage fixe sur tout le geste : la main ne change pas de taille d'une image à l'autre.
  const vues=Array.from({length:25},(_,i)=>main(sig,i/24)),tous=vues.flat();
  const xs=tous.map(p=>p[0]),ys=tous.map(p=>p[1]),marge=14;
  const k=Math.min((w-2*marge)/Math.max(.5,Math.max(...xs)-Math.min(...xs)),(h-2*marge)/Math.max(.5,Math.max(...ys)-Math.min(...ys)));
  const mx=(Math.min(...xs)+Math.max(...xs))/2,my=(Math.min(...ys)+Math.max(...ys))/2;
  const place=([x,y]:number[])=>[w/2+(x-mx)*k,h/2+(y-my)*k];
  if(amplitude(sig)>.04){   // trajet du poignet, en pointillés
    c.save();c.setLineDash([3,6]);c.strokeStyle="rgba(145,246,255,.35)";c.lineWidth=2;c.beginPath();
    vues.forEach((v,i)=>{const [x,y]=place(v[0]);c[i?"lineTo":"moveTo"](x,y);});c.stroke();c.restore();
  }
  const pts=main(sig,t).map(place);
  c.lineWidth=Math.max(2,w/90);c.lineCap=c.lineJoin="round";c.strokeStyle="#4293ad";c.shadowColor="#48d9df";c.shadowBlur=8;
  for(const chaine of DOIGTS){c.beginPath();chaine.forEach((n,i)=>c[i?"lineTo":"moveTo"](pts[n][0],pts[n][1]));c.stroke();}
  c.fillStyle="#91f6ff";
  for(const [x,y] of pts){c.beginPath();c.arc(x,y,Math.max(2.4,w*.011),0,2*Math.PI);c.fill();}
}

/** Rejoue un geste en boucle, comme une courte vidéo. Avec « réduire les animations », image fixe et bouton de lecture. */
export function HandPlayer({signature,label}:{signature:Signature;label:string}){
  const canvas=useRef<HTMLCanvasElement>(null);
  const [calme]=useState(()=>typeof matchMedia==="function"&&matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [lecture,setLecture]=useState(!calme);
  useEffect(()=>{
    const cv=canvas.current;
    if(!cv||signature.length<2)return;
    if(!lecture){dessiner(cv,signature,.7);return;}
    let id=0;const debut=performance.now();
    const boucle=(now:number)=>{
      const t=Math.min(1,((now-debut)%(MOUVEMENT+PAUSE))/MOUVEMENT);
      dessiner(cv,signature,t*t*(3-2*t));   // départ et arrivée en douceur
      id=requestAnimationFrame(boucle);
    };
    id=requestAnimationFrame(boucle);
    return()=>cancelAnimationFrame(id);
  },[signature,lecture]);
  return <figure className="hand-player">
    <canvas ref={canvas} role="img" aria-label={label}/>
    {calme&&<button type="button" className="outline" onClick={()=>setLecture(v=>!v)}>{lecture?<Pause/>:<Play/>}{lecture?"Pause":"Voir le geste"}</button>}
  </figure>;
}

// Geste intégré « Suivi du doigt » : index tendu, trois autres doigts repliés, la main décrit un cercle.
const POSE_DOIGT=[[-.45,-.25,0],[-.65,-.5,0],[-.5,-.7,0],[-.3,-.85,0],
  [-.5,-1,0],[-.52,-1.5,0],[-.54,-1.85,0],[-.55,-2.15,0],
  [-.17,-1.05,0],[-.17,-1.45,0],[-.15,-1.15,0],[-.12,-.85,0],
  [.17,-1,0],[.17,-1.4,0],[.17,-1.1,0],[.15,-.83,0],
  [.5,-.9,0],[.5,-1.3,0],[.47,-1,0],[.4,-.78,0]].flat();
export const SIGNATURE_SUIVI_DOIGT:Signature=Array.from({length:8},(_,i)=>{
  const a=2*Math.PI*i/7;
  return [...POSE_DOIGT,(.07*Math.cos(a)-.07)*4,.07*Math.sin(a)*4];
});
