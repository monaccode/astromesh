// "Otro framework no te va a hacer FDE" (2026-10-07): promo de la masterclass FDE de la Academia.
// ~34 s, 9:16, sin voz ni subtítulos: el texto vive dentro de cada escena. Arte de la estación en pixel art.
import React from 'react';
import {AbsoluteFill, Audio, Img, Sequence, interpolate, random, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {loadFont as loadPixel} from '@remotion/google-fonts/Silkscreen';
import {C, Scene, clamp, ease, mono, sans} from './kit';

const pixel = loadPixel('normal', {weights: ['400'], subsets: ['latin']}).fontFamily;
const D = [150, 180, 270, 240, 180];
const starts = (ds: number[]) => ds.reduce<number[]>((a, _, i) => [...a, i ? a[i - 1] + ds[i - 1] : 0], []);
export const FDE_FRAMES = D.reduce((a, b) => a + b, 0);

const CY = C.cyan, AM = C.amber;
const fade = (f: number, from: number, len = 14) => interpolate(f, [from, from + len], [0, 1], clamp);
const up = (f: number, from: number) => `translateY(${(1 - fade(f, from, 18)) * 40}px)`;
const B: React.FC<{c?: string; children: React.ReactNode}> = ({c = CY, children}) => <b style={{fontWeight: 800, color: c}}>{children}</b>;
const Big: React.FC<{top: number; from: number; size?: number; children: React.ReactNode}> = ({top, from, size = 96, children}) => {
  const f = useCurrentFrame();
  return <div style={{position: 'absolute', top, left: 70, right: 70, fontFamily: sans, fontWeight: 300, fontSize: size, lineHeight: 1.06, color: C.g2,
    opacity: fade(f, from), transform: up(f, from)}}>{children}</div>;
};
const Pix: React.FC<{top: number; from: number; size?: number; c?: string; center?: boolean; children: React.ReactNode}> = ({top, from, size = 34, c = AM, center, children}) => {
  const f = useCurrentFrame();
  return <div style={{position: 'absolute', top, left: 70, right: 70, textAlign: center ? 'center' : 'left', fontFamily: pixel, fontSize: size, color: c, opacity: fade(f, from, 8)}}>{children}</div>;
};
const sprite = (n: string) => staticFile(`academia/${n}.png`);

// 1 · Opinión impopular, con un golpe de glitch
const S1: React.FC<{d: number}> = ({d}) => {
  const f = useCurrentFrame();
  const glitch = f > 55 && f < 70 ? (random('g' + f) - 0.5) * 30 : 0;
  return (
    <Scene d={d}>
      <Pix top={300} from={0} size={44}>Opinión impopular</Pix>
      <div style={{position: 'absolute', top: 420, left: 70, right: 70, fontFamily: sans, fontWeight: 300, fontSize: 132, lineHeight: 1.02, color: C.g2,
        opacity: fade(f, 12), transform: `translateX(${glitch}px)`, textShadow: glitch ? `${-glitch / 3}px 0 ${C.red}, ${glitch / 3}px 0 ${CY}` : 'none'}}>
        Otro framework no te va a hacer <B>FDE</B>.
      </div>
      <Big top={1180} from={80} size={52}>Aprender una librería más no es el trabajo.</Big>
    </Scene>
  );
};

// 2 · El agente es el 10%
const PARTES = ['costo por conversación', 'compuertas', 'trazas', 'el lunes a las 3 AM'];
const S2: React.FC<{d: number}> = ({d}) => {
  const f = useCurrentFrame();
  const diez = interpolate(f, [15, 35], [0, 10], {...clamp, easing: ease});
  const noventa = interpolate(f, [55, 110], [0, 90], {...clamp, easing: ease});
  return (
    <Scene d={d}>
      <Big top={280} from={0} size={84}>Hacer un agente es el <B>10%</B>.</Big>
      <div style={{position: 'absolute', left: 70, top: 560, width: 940, height: 130, borderRadius: 16, border: '1px solid rgba(255,255,255,.1)', overflow: 'hidden', display: 'flex'}}>
        <div style={{width: `${diez}%`, background: `linear-gradient(135deg, ${CY}, #06b6d4)`}} />
        <div style={{width: `${noventa}%`, background: `repeating-linear-gradient(135deg, ${AM}55 0 20px, ${AM}22 20px 40px)`, display: 'grid', placeItems: 'center',
          fontFamily: pixel, fontSize: 60, color: AM}}>{noventa > 60 ? '90%' : ''}</div>
      </div>
      {PARTES.map((t, i) => (
        <div key={t} style={{position: 'absolute', left: 70, top: 750 + i * 105, fontFamily: mono, fontSize: 34, color: AM,
          border: `1px solid ${AM}66`, background: `${AM}14`, borderRadius: 10, padding: '14px 20px', opacity: fade(f, 90 + i * 12, 8), transform: up(f, 90 + i * 12)}}>{t}</div>
      ))}
      <Big top={1200} from={150} size={64}>El otro <B c={AM}>90%</B> es lo que se paga.</Big>
    </Scene>
  );
};

// 3 · Un día, 8 estaciones
const EST = [['muelle', 'Setup'], ['forja', 'Loop y tools'], ['mercado', 'Router'], ['archivo', 'RAG'], ['ascensor', 'Contexto y caché'], ['aduana', 'Compuertas'], ['torre', 'Trazas'], ['bolsa', 'Costo']];
const S3: React.FC<{d: number}> = ({d}) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  return (
    <Scene d={d}>
      <Big top={270} from={0} size={76}>Un día. Tu propio harness, <B>desde cero</B>.</Big>
      {EST.map(([n, t], i) => {
        const s = spring({frame: f - 40 - i * 16, fps, config: {damping: 12}});
        const x = 70 + (i % 2) * 480, y = 560 + Math.floor(i / 2) * 175;
        return (
          <div key={n} style={{position: 'absolute', left: x, top: y, width: 460, height: 155, display: 'flex', alignItems: 'center', gap: 22, padding: '0 22px', boxSizing: 'border-box',
            borderRadius: 16, border: '1px solid rgba(255,255,255,.08)', background: 'rgba(255,255,255,.03)', opacity: Math.min(1, s * 1.5), transform: `scale(${0.7 + 0.3 * s})`}}>
            <Img src={sprite(n)} style={{width: 110, height: 110, objectFit: 'contain', imageRendering: 'pixelated'}} />
            <div>
              <div style={{fontFamily: pixel, fontSize: 26, color: AM}}>{i + 1} · {n}</div>
              <div style={{fontFamily: sans, fontWeight: 800, fontSize: 36, color: '#f1f5f9', lineHeight: 1.1}}>{t}</div>
            </div>
          </div>
        );
      })}
      <Big top={1290} from={190} size={44}>Sin framework. Lo prueba <B>un modelo real</B>.</Big>
    </Scene>
  );
};

// 4 · 3 cupos gratis: la ruleta recorre los 12 y se queda en 3
const GANAN = [1, 5, 10];
const S4: React.FC<{d: number}> = ({d}) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const girando = f >= 40 && f < 130;
  const foco = girando ? Math.floor((f - 40) / 3) % 12 : -1;
  const tres = spring({frame: f - 135, fps, config: {damping: 10}});
  return (
    <Scene d={d}>
      <div style={{position: 'absolute', top: 280, left: 0, right: 0, textAlign: 'center', fontFamily: pixel, fontSize: 300, lineHeight: 1, color: AM,
        textShadow: `0 0 60px ${AM}88`, transform: `scale(${0.4 + 0.6 * tres})`, opacity: Math.min(1, tres * 2)}}>3</div>
      <div style={{position: 'absolute', top: 600, left: 0, right: 0, textAlign: 'center', fontFamily: sans, fontWeight: 300, fontSize: 86, color: C.g2, opacity: fade(f, 140)}}>
        cupos <B c={AM}>gratis</B>
      </div>
      <div style={{position: 'absolute', left: 70, top: 790, width: 940, display: 'grid', gridTemplateColumns: 'repeat(6, 1fr)', gap: 16, opacity: fade(f, 10)}}>
        {Array.from({length: 12}, (_, i) => {
          const gana = f >= 130 && GANAN.includes(i);
          const on = gana || i === foco;
          return <div key={i} style={{height: 120, borderRadius: 16, border: `3px solid ${on ? AM : 'rgba(255,255,255,.14)'}`,
            background: gana ? AM : i === foco ? `${AM}44` : 'rgba(255,255,255,.03)', boxShadow: on ? `0 0 30px ${AM}88` : 'none'}} />;
        })}
      </div>
      <Pix top={1110} from={150} size={34} c={C.g2} center>12 seleccionados · sorteo en vivo</Pix>
      <Pix top={1170} from={165} size={40} center>miércoles 21/10</Pix>
    </Scene>
  );
};

// 5 · Despegue: fecha, precio y dónde postular
const S5: React.FC<{d: number}> = ({d}) => {
  const f = useCurrentFrame();
  const tiembla = f > 20 && f < 90 ? (random('t' + f) - 0.5) * 6 : 0;
  return (
    <Scene d={d}>
      <Img src={sprite('cohetes')} style={{position: 'absolute', left: 700, top: 300, width: 248, height: 420, imageRendering: 'pixelated',
        transform: `translateX(${tiembla}px)`, filter: `drop-shadow(0 0 ${30 + 30 * fade(f, 20)}px ${AM}66)`, opacity: fade(f, 0)}} />
      <Pix top={300} from={0} size={36}>Despegue</Pix>
      <Big top={370} from={8} size={96}>Sáb <B>24/10</B></Big>
      <Big top={490} from={20} size={44}>09:00 a 18:00 ART · en vivo</Big>
      <div style={{position: 'absolute', left: 70, top: 640, fontFamily: sans, fontWeight: 800, fontSize: 92, color: AM, opacity: fade(f, 40), transform: up(f, 40)}}>
        USD 97 <s style={{fontWeight: 500, fontSize: 54, color: C.g3}}>127</s>
      </div>
      <Pix top={770} from={50} size={30} c={C.g3}>precio promocional</Pix>
      <div style={{position: 'absolute', left: 70, right: 70, top: 900, padding: '34px 40px', borderRadius: 18, border: `3px solid ${CY}`, background: `${CY}18`,
        opacity: fade(f, 70), transform: up(f, 70)}}>
        <div style={{fontFamily: sans, fontWeight: 500, fontSize: 46, color: C.g2}}>Postulá con tu LinkedIn</div>
        <div style={{fontFamily: pixel, fontSize: 48, color: CY, marginTop: 12}}>academia.fainansu.tech</div>
      </div>
      <Img src={staticFile('astromesh-logo.png')} style={{position: 'absolute', left: 290, top: 1200, width: 500, opacity: fade(f, 100), filter: 'drop-shadow(0 0 40px rgba(0,212,255,.35))'}} />
    </Scene>
  );
};

export const FdeReel: React.FC<{music: boolean; musica?: string}> = ({music, musica = 'music.mp3'}) => {
  const st = starts(D);
  return (
    <AbsoluteFill style={{background: C.bg}}>
      {[S1, S2, S3, S4, S5].map((S, i) => <Sequence key={i} from={st[i]} durationInFrames={D[i]}><S d={D[i]} /></Sequence>)}
      {music && <Audio src={staticFile(musica)} volume={(f) => interpolate(f, [0, 20, FDE_FRAMES - 45, FDE_FRAMES], [0, 0.7, 0.7, 0], clamp)} />}
    </AbsoluteFill>
  );
};
