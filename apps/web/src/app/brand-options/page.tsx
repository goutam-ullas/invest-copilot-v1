type LogoVariant =
  | "elephantCore"
  | "elephantAperture"
  | "elephantSignal"
  | "elephantMono"
  | "elephantTile"
  | "aperturePrime"
  | "apertureOrbit"
  | "apertureLens"
  | "apertureGate"
  | "apertureSignal"
  | "apertureTile"
  | "tilePrime"
  | "tileSoft"
  | "tileOrbit"
  | "tileLens"
  | "tileSignal"
  | "tileMono"
  | "foldedAperture"
  | "reasoningKnotOriginal"
  | "insightBloomOriginal"
  | "quietAxis"
  | "signalCurve"
  | "foldedMono"
  | "knotClean"
  | "knotLoop"
  | "knotMono"
  | "insightFold"
  | "insightFacet"
  | "insightMono";

const BLUE = "#1183D1";
const BLUE_2 = "#62C9FF";
const INK = "#0B1220";
const PAPER = "#F8FBFF";
const MUTED = "#5D6B7C";

type LogoItem = {
  variant: LogoVariant;
  title: string;
  tone: string;
  body: string;
  dark?: boolean;
  recommended?: boolean;
};

type LogoSection = {
  title: string;
  note: string;
  items: LogoItem[];
};

function LogoMark({ variant, size = 112, reverse = false }: { variant: LogoVariant; size?: number; reverse?: boolean }) {
  if (variant === "elephantCore") return <ElephantCoreSymbol size={size} reverse={reverse} />;
  if (variant === "elephantAperture") return <ElephantApertureSymbol size={size} reverse={reverse} />;
  if (variant === "elephantSignal") return <ElephantSignalSymbol size={size} reverse={reverse} />;
  if (variant === "elephantMono") return <ElephantMonoSymbol size={size} reverse={reverse} />;
  if (variant === "elephantTile") return <ElephantTileSymbol size={size} reverse={reverse} />;
  if (variant === "aperturePrime") return <AperturePrimeMark size={size} reverse={reverse} />;
  if (variant === "apertureOrbit") return <ApertureOrbitMark size={size} reverse={reverse} />;
  if (variant === "apertureLens") return <ApertureLensMark size={size} reverse={reverse} />;
  if (variant === "apertureGate") return <ApertureGateMark size={size} reverse={reverse} />;
  if (variant === "apertureSignal") return <ApertureSignalMark size={size} reverse={reverse} />;
  if (variant === "apertureTile") return <TilePrimeMark size={size} />;
  if (variant === "tilePrime") return <TilePrimeMark size={size} />;
  if (variant === "tileSoft") return <TileSoftMark size={size} />;
  if (variant === "tileOrbit") return <TileOrbitMark size={size} />;
  if (variant === "tileLens") return <TileLensMark size={size} />;
  if (variant === "tileSignal") return <TileSignalMark size={size} />;
  if (variant === "tileMono") return <TileMonoMark size={size} />;
  if (variant === "foldedAperture") return <FoldedApertureSymbol size={size} reverse={reverse} />;
  if (variant === "reasoningKnotOriginal") return <ReasoningKnotOriginalSymbol size={size} reverse={reverse} />;
  if (variant === "insightBloomOriginal") return <InsightBloomOriginalSymbol size={size} reverse={reverse} />;
  if (variant === "quietAxis") return <QuietAxisSymbol size={size} reverse={reverse} />;
  if (variant === "signalCurve") return <SignalCurveSymbol size={size} reverse={reverse} />;
  if (variant === "foldedMono") return <FoldedMonoSymbol size={size} reverse={reverse} />;
  if (variant === "knotClean") return <KnotCleanSymbol size={size} reverse={reverse} />;
  if (variant === "knotLoop") return <KnotLoopSymbol size={size} reverse={reverse} />;
  if (variant === "knotMono") return <KnotMonoSymbol size={size} reverse={reverse} />;
  if (variant === "insightFold") return <InsightFoldSymbol size={size} reverse={reverse} />;
  if (variant === "insightFacet") return <InsightFacetSymbol size={size} reverse={reverse} />;
  return <InsightMonoSymbol size={size} reverse={reverse} />;
}

function colors(reverse = false) {
  return {
    blue: BLUE,
    blue2: BLUE_2,
    ink: reverse ? PAPER : INK,
    paper: reverse ? INK : PAPER,
  };
}

function ElephantCoreSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const earRight = reverse ? PAPER : BLUE_2;
  const centre = PAPER;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M22 57C22 42 31 30 46 23L61 30L54 46L51 69L40 98C29 95 22 87 22 75V57Z" fill={BLUE} />
      <path d="M106 57C106 42 97 30 82 23L67 30L74 46L77 69L88 98C99 95 106 87 106 75V57Z" fill={earRight} />
      <path d="M52 31L64 23L76 31L82 49L72 55L67 106H61L56 55L46 49L52 31Z" fill={centre} />
      <path d="M42 57C46 58 49 62 50 69C46 69 43 67 40 62L42 57Z" fill={centre} />
      <path d="M86 57C82 58 79 62 78 69C82 69 85 67 88 62L86 57Z" fill={centre} />
      <path d="M57 87L61 106H67L71 87Z" fill={BLUE} opacity="0.28" />
    </svg>
  );
}

function ElephantApertureSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const earRight = reverse ? PAPER : BLUE_2;
  const centre = PAPER;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M23 56C23 42 30 31 44 24L60 30L54 46L50 64L41 95C29 91 23 83 23 72V56Z" fill={BLUE} />
      <path d="M105 56C105 42 98 31 84 24L68 30L74 46L78 64L87 95C99 91 105 83 105 72V56Z" fill={earRight} />
      <path d="M53 30L64 24L75 30L81 48L72 54L69 104H59L56 54L47 48L53 30Z" fill={centre} />
      <path d="M44 60C47 60 49 62 50 66C47 67 44 66 42 63L44 60Z" fill={BLUE} />
      <path d="M84 60C81 60 79 62 78 66C81 67 84 66 86 63L84 60Z" fill={BLUE} />
    </svg>
  );
}

function ElephantSignalSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const earRight = reverse ? PAPER : BLUE_2;
  const centre = PAPER;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M24 58C24 44 31 33 45 26L60 31L54 47L51 68L43 92C31 89 24 81 24 70V58Z" fill={BLUE} />
      <path d="M104 58C104 44 97 33 83 26L68 31L74 47L77 68L85 92C97 89 104 81 104 70V58Z" fill={earRight} />
      <path d="M53 31L64 25L75 31L80 48L71 54L67 103H61L57 54L48 48L53 31Z" fill={centre} />
      <path d="M40 61C44 62 47 66 48 72C44 71 41 69 38 64L40 61Z" fill={centre} />
      <path d="M88 61C84 62 81 66 80 72C84 71 87 69 90 64L88 61Z" fill={centre} />
      <circle cx="92" cy="33" r="5" fill={BLUE_2} />
    </svg>
  );
}

function ElephantMonoSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const ink = reverse ? PAPER : BLUE;
  const centre = reverse ? INK : PAPER;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M22 57C22 42 31 30 46 23L64 31L82 23C97 30 106 42 106 57V75C106 87 99 95 88 98L77 69L74 46L67 30L64 23L61 30L54 46L51 69L40 98C29 95 22 87 22 75V57Z" fill={ink} />
      <path d="M52 31L64 23L76 31L82 49L72 55L67 106H61L56 55L46 49L52 31Z" fill={centre} />
      <path d="M42 57C46 58 49 62 50 69C46 69 43 67 40 62L42 57Z" fill={centre} />
      <path d="M86 57C82 58 79 62 78 69C82 69 85 67 88 62L86 57Z" fill={centre} />
    </svg>
  );
}

function ElephantTileSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const tile = reverse ? PAPER : BLUE;
  const inner = reverse ? INK : PAPER;
  const accent = reverse ? BLUE : BLUE_2;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <rect x="16" y="16" width="96" height="96" rx="24" fill={tile} />
      <path d="M33 59C33 48 39 39 50 34L61 39L57 51L55 66L48 87C39 85 33 79 33 70V59Z" fill={inner} opacity="0.96" />
      <path d="M95 59C95 48 89 39 78 34L67 39L71 51L73 66L80 87C89 85 95 79 95 70V59Z" fill={accent} opacity="0.92" />
      <path d="M55 39L64 34L73 39L77 53L70 58L67 94H61L58 58L51 53L55 39Z" fill={inner} />
      <path d="M48 60C51 61 53 64 54 69C51 69 49 67 47 64L48 60Z" fill={tile} />
      <path d="M80 60C77 61 75 64 74 69C77 69 79 67 81 64L80 60Z" fill={tile} />
    </svg>
  );
}

function AperturePrimeMark({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const c = colors(reverse);
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 20C40 20 22 39 22 64s18 44 42 44c19 0 35-12 41-29" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M64 37C49 37 38 48 38 64s11 27 26 27c12 0 22-8 25-19" fill="none" stroke={c.ink} strokeWidth="7" strokeLinecap="round" />
      <circle cx="87" cy="39" r="7" fill={c.blue2} />
      <circle cx="64" cy="64" r="5" fill={c.blue} />
    </svg>
  );
}

function ApertureOrbitMark({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const c = colors(reverse);
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M37 89C23 73 23 51 37 36C51 21 75 20 91 33" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M91 39C105 55 105 77 91 92C77 107 53 108 37 95" fill="none" stroke={c.ink} strokeWidth="8" strokeLinecap="round" />
      <path d="M49 64C49 55 55 49 64 49s15 6 15 15s-6 15-15 15" fill="none" stroke={c.blue} strokeWidth="7" strokeLinecap="round" />
      <circle cx="64" cy="64" r="5" fill={c.ink} />
      <circle cx="93" cy="35" r="6" fill={c.blue2} />
    </svg>
  );
}

function ApertureLensMark({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const c = colors(reverse);
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 22C41 22 23 40 23 64s18 42 41 42c21 0 38-15 41-35" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M43 64C49 52 56 47 64 47s15 5 21 17c-6 12-13 17-21 17s-15-5-21-17Z" fill="none" stroke={c.ink} strokeWidth="7" strokeLinejoin="round" />
      <circle cx="64" cy="64" r="5" fill={c.blue} />
      <circle cx="96" cy="49" r="6" fill={c.blue2} />
    </svg>
  );
}

function ApertureGateMark({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const c = colors(reverse);
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M44 30C32 38 25 50 25 64s7 26 19 34" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M84 30C96 38 103 50 103 64S96 90 84 98" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M52 44C44 49 40 56 40 64s4 15 12 20" fill="none" stroke={c.ink} strokeWidth="7" strokeLinecap="round" />
      <path d="M76 44C84 49 88 56 88 64s-4 15-12 20" fill="none" stroke={c.ink} strokeWidth="7" strokeLinecap="round" />
      <circle cx="64" cy="64" r="6" fill={c.blue2} />
    </svg>
  );
}

function ApertureSignalMark({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const c = colors(reverse);
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M62 22C39 23 22 41 22 64s18 42 42 42c15 0 28-7 36-18" fill="none" stroke={c.blue} strokeWidth="9" strokeLinecap="round" />
      <path d="M62 40C49 41 40 51 40 64s10 24 24 24c8 0 15-3 20-9" fill="none" stroke={c.ink} strokeWidth="7" strokeLinecap="round" />
      <path d="M66 64H93" stroke={c.blue2} strokeWidth="7" strokeLinecap="round" />
      <circle cx="64" cy="64" r="5" fill={c.ink} />
      <circle cx="99" cy="64" r="7" fill={c.blue} />
    </svg>
  );
}

function TileBase({ children, radius = 24, dark = false, size }: { children: React.ReactNode; radius?: number; dark?: boolean; size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <rect x="16" y="16" width="96" height="96" rx={radius} fill={dark ? INK : BLUE} />
      {children}
    </svg>
  );
}

function TilePrimeMark({ size }: { size: number }) {
  return (
    <TileBase size={size}>
      <path d="M65 39C51 39 41 50 41 64s10 25 24 25c11 0 20-7 23-17" fill="none" stroke={PAPER} strokeWidth="8" strokeLinecap="round" />
      <path d="M65 51C58 51 53 56 53 64s5 13 12 13c5 0 10-3 12-8" fill="none" stroke={BLUE_2} strokeWidth="6" strokeLinecap="round" />
      <circle cx="87" cy="45" r="5" fill={PAPER} />
      <circle cx="65" cy="64" r="4" fill={PAPER} />
    </TileBase>
  );
}

function TileSoftMark({ size }: { size: number }) {
  return (
    <TileBase size={size} radius={30}>
      <path d="M64 38C49 38 38 49 38 64s11 26 26 26c12 0 22-8 26-20" fill="none" stroke={PAPER} strokeWidth="8" strokeLinecap="round" />
      <path d="M64 51C56 51 51 56 51 64s5 13 13 13c6 0 10-3 13-8" fill="none" stroke={BLUE_2} strokeWidth="6" strokeLinecap="round" />
      <circle cx="86" cy="43" r="5" fill={BLUE_2} />
      <circle cx="64" cy="64" r="4" fill={PAPER} />
    </TileBase>
  );
}

function TileOrbitMark({ size }: { size: number }) {
  return (
    <TileBase size={size} dark>
      <path d="M42 83C31 70 32 51 44 40C56 29 76 29 88 40" fill="none" stroke={BLUE} strokeWidth="8" strokeLinecap="round" />
      <path d="M86 46C96 59 95 77 83 88C71 99 51 99 40 88" fill="none" stroke={PAPER} strokeWidth="7" strokeLinecap="round" />
      <path d="M53 64C53 57 58 52 65 52s12 5 12 12s-5 12-12 12" fill="none" stroke={BLUE_2} strokeWidth="6" strokeLinecap="round" />
      <circle cx="89" cy="42" r="5" fill={BLUE_2} />
      <circle cx="65" cy="64" r="4" fill={PAPER} />
    </TileBase>
  );
}

function TileLensMark({ size }: { size: number }) {
  return (
    <TileBase size={size}>
      <path d="M39 64C46 51 55 45 64 45s18 6 25 19c-7 13-16 19-25 19s-18-6-25-19Z" fill="none" stroke={PAPER} strokeWidth="7" strokeLinejoin="round" />
      <path d="M64 38C49 38 38 49 38 64s11 26 26 26c13 0 23-9 26-22" fill="none" stroke={BLUE_2} strokeWidth="6" strokeLinecap="round" />
      <circle cx="64" cy="64" r="6" fill={PAPER} />
      <circle cx="91" cy="48" r="5" fill={BLUE_2} />
    </TileBase>
  );
}

function TileSignalMark({ size }: { size: number }) {
  return (
    <TileBase size={size}>
      <path d="M61 39C48 40 39 50 39 64s10 25 25 25c10 0 19-5 23-14" fill="none" stroke={PAPER} strokeWidth="8" strokeLinecap="round" />
      <path d="M61 52C55 53 51 58 51 64s5 12 13 12c5 0 9-2 12-6" fill="none" stroke={BLUE_2} strokeWidth="6" strokeLinecap="round" />
      <path d="M66 64H88" stroke={PAPER} strokeWidth="7" strokeLinecap="round" />
      <circle cx="94" cy="64" r="6" fill={BLUE_2} />
      <circle cx="64" cy="64" r="4" fill={PAPER} />
    </TileBase>
  );
}

function TileMonoMark({ size }: { size: number }) {
  return (
    <TileBase size={size} radius={22}>
      <path d="M65 39C51 39 41 50 41 64s10 25 24 25c11 0 20-7 23-17" fill="none" stroke={PAPER} strokeWidth="9" strokeLinecap="round" />
      <path d="M65 53C58 53 54 57 54 64s4 11 11 11" fill="none" stroke={PAPER} strokeWidth="7" strokeLinecap="round" opacity="0.92" />
      <circle cx="87" cy="45" r="5" fill={PAPER} />
      <circle cx="65" cy="64" r="4" fill={PAPER} />
    </TileBase>
  );
}

function FoldedApertureSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 20C75 38 78 51 72 64C66 77 53 84 32 88C43 70 50 58 56 45C59 38 61 30 64 20Z" fill={BLUE} />
      <path d="M108 64C90 75 77 78 64 72C51 66 44 53 40 32C58 43 70 50 83 56C90 59 98 61 108 64Z" fill={BLUE_2} />
      <path d="M64 108C53 90 50 77 56 64C62 51 75 44 96 40C85 58 78 70 72 83C69 90 67 98 64 108Z" fill={BLUE} />
      <path d="M20 64C38 53 51 50 64 56C77 62 84 75 88 96C70 85 58 78 45 72C38 69 30 67 20 64Z" fill={dark} />
      <circle cx="64" cy="64" r="7" fill={PAPER} />
    </svg>
  );
}

function ReasoningKnotOriginalSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M41 31C53 20 73 21 85 34C94 44 95 58 88 69" fill="none" stroke={BLUE} strokeWidth="12" strokeLinecap="round" />
      <path d="M86 39C98 51 97 73 84 85C74 94 60 95 49 88" fill="none" stroke={dark} strokeWidth="12" strokeLinecap="round" />
      <path d="M87 87C75 98 53 97 42 84C33 74 32 60 39 49" fill="none" stroke={BLUE} strokeWidth="12" strokeLinecap="round" />
      <path d="M40 89C28 77 29 55 42 43C52 34 66 33 77 40" fill="none" stroke={BLUE_2} strokeWidth="12" strokeLinecap="round" />
      <circle cx="64" cy="64" r="6" fill={PAPER} />
    </svg>
  );
}

function InsightBloomOriginalSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <ellipse cx="64" cy="34" rx="12" ry="26" fill={BLUE} />
      <ellipse cx="88" cy="52" rx="12" ry="26" fill={BLUE_2} transform="rotate(72 88 52)" />
      <ellipse cx="79" cy="82" rx="12" ry="26" fill={dark} transform="rotate(144 79 82)" />
      <ellipse cx="49" cy="82" rx="12" ry="26" fill={BLUE} transform="rotate(216 49 82)" />
      <ellipse cx="40" cy="52" rx="12" ry="26" fill={BLUE_2} transform="rotate(288 40 52)" />
      <circle cx="64" cy="64" r="9" fill={PAPER} />
    </svg>
  );
}

function QuietAxisSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 22L80 52L110 64L80 76L64 106L48 76L18 64L48 52L64 22Z" fill={BLUE} />
      <path d="M64 44L73 60L90 64L73 68L64 84L55 68L38 64L55 60L64 44Z" fill={dark} />
      <circle cx="96" cy="36" r="6" fill={BLUE_2} />
    </svg>
  );
}

function SignalCurveSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 24C45 24 30 39 30 58C30 77 45 92 64 92" fill="none" stroke={BLUE} strokeWidth="12" strokeLinecap="round" />
      <path d="M64 42C55 42 48 49 48 58C48 67 55 74 64 74" fill="none" stroke={dark} strokeWidth="10" strokeLinecap="round" />
      <path d="M64 58H92" stroke={BLUE_2} strokeWidth="10" strokeLinecap="round" />
      <circle cx="99" cy="58" r="8" fill={BLUE} />
      <circle cx="64" cy="58" r="5" fill={dark} />
    </svg>
  );
}

function FoldedMonoSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const ink = reverse ? PAPER : BLUE;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 22C76 40 80 52 75 64C70 76 55 83 32 88C44 70 51 57 56 44C59 37 61 30 64 22Z" fill={ink} />
      <path d="M106 64C88 76 76 80 64 75C52 70 45 55 40 32C58 44 71 51 84 56C91 59 98 61 106 64Z" fill={ink} opacity="0.82" />
      <path d="M64 106C52 88 48 76 53 64C58 52 73 45 96 40C84 58 77 71 72 84C69 91 67 98 64 106Z" fill={ink} />
      <path d="M22 64C40 52 52 48 64 53C76 58 83 73 88 96C70 84 57 77 44 72C37 69 30 67 22 64Z" fill={ink} opacity="0.82" />
      <circle cx="64" cy="64" r="7" fill={reverse ? INK : PAPER} />
    </svg>
  );
}

function KnotCleanSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  const centre = reverse ? INK : PAPER;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M43 44C52 29 73 26 86 38C97 48 99 63 90 75" fill="none" stroke={BLUE} strokeWidth="10" strokeLinecap="round" />
      <path d="M86 53C98 67 94 88 77 96C64 103 49 98 41 85" fill="none" stroke={BLUE_2} strokeWidth="10" strokeLinecap="round" />
      <path d="M50 91C34 83 29 63 38 48C46 37 59 33 72 37" fill="none" stroke={dark} strokeWidth="10" strokeLinecap="round" />
      <circle cx="64" cy="64" r="7" fill={centre} />
      <circle cx="64" cy="64" r="3.5" fill={BLUE} />
    </svg>
  );
}

function KnotLoopSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 30H78C90 30 98 39 98 51C98 64 89 73 76 73H52C39 73 30 82 30 94" fill="none" stroke={BLUE} strokeWidth="10" strokeLinecap="round" />
      <path d="M64 98H50C38 98 30 89 30 77C30 64 39 55 52 55H76C89 55 98 46 98 34" fill="none" stroke={dark} strokeWidth="10" strokeLinecap="round" />
      <path d="M49 55C56 44 65 37 78 30" fill="none" stroke={BLUE_2} strokeWidth="8" strokeLinecap="round" />
      <path d="M79 73C72 84 63 91 50 98" fill="none" stroke={BLUE_2} strokeWidth="8" strokeLinecap="round" />
      <circle cx="64" cy="64" r="5" fill={reverse ? INK : PAPER} />
    </svg>
  );
}

function KnotMonoSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const ink = reverse ? PAPER : BLUE;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M43 44C52 29 73 26 86 38C99 50 99 70 86 84C73 98 52 99 40 86C28 73 29 53 43 44Z" fill="none" stroke={ink} strokeWidth="10" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M45 84C57 76 69 68 83 45" fill="none" stroke={ink} strokeWidth="8" strokeLinecap="round" opacity="0.72" />
      <circle cx="64" cy="64" r="6" fill={reverse ? INK : PAPER} />
    </svg>
  );
}

function InsightFoldSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 22L96 58L76 66L64 46Z" fill={BLUE_2} />
      <path d="M96 58L64 106L54 78L76 66Z" fill={BLUE} />
      <path d="M64 106L32 70L54 78L64 82Z" fill={dark} />
      <path d="M32 70L64 22L64 46L54 78Z" fill={BLUE} />
      <circle cx="64" cy="64" r="7" fill={PAPER} />
    </svg>
  );
}

function InsightFacetSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const dark = reverse ? PAPER : INK;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 20L84 54L64 66L44 54Z" fill={BLUE} />
      <path d="M84 54L106 88L72 82L64 66Z" fill={BLUE_2} />
      <path d="M44 54L22 88L56 82L64 66Z" fill={dark} />
      <path d="M56 82H72L64 108Z" fill={BLUE} />
      <circle cx="64" cy="66" r="6" fill={PAPER} />
    </svg>
  );
}

function InsightMonoSymbol({ size, reverse = false }: { size: number; reverse?: boolean }) {
  const ink = reverse ? PAPER : BLUE;
  return (
    <svg width={size} height={size} viewBox="0 0 128 128" aria-hidden="true">
      <path d="M64 22L96 58L76 66L64 46Z" fill={ink} opacity="0.68" />
      <path d="M96 58L64 106L54 78L76 66Z" fill={ink} />
      <path d="M64 106L32 70L54 78L64 82Z" fill={ink} opacity="0.82" />
      <path d="M32 70L64 22L64 46L54 78Z" fill={ink} />
      <circle cx="64" cy="64" r="7" fill={reverse ? INK : PAPER} />
    </svg>
  );
}

function WordLogo({ variant, reverse = false }: { variant: LogoVariant; reverse?: boolean }) {
  return (
    <div className="wordLogo" role="img" aria-label="Dawo logo option">
      <LogoMark variant={variant} reverse={reverse} />
      <span className={`wordText${reverse ? " reverse" : ""}`}>Dawo</span>
    </div>
  );
}

function ScaleRow({ variant, reverse = false }: { variant: LogoVariant; reverse?: boolean }) {
  return (
    <div className="scaleRow" aria-hidden="true">
      <span className="symbolSlot large">
        <LogoMark variant={variant} size={74} reverse={reverse} />
      </span>
      <span className="symbolSlot medium">
        <LogoMark variant={variant} size={48} reverse={reverse} />
      </span>
      <span className="symbolSlot small">
        <LogoMark variant={variant} size={28} reverse={reverse} />
      </span>
      <span className="navPill">
        <LogoMark variant={variant} size={26} reverse={reverse} />
        <span>Dawo</span>
      </span>
    </div>
  );
}

const sections: LogoSection[] = [
  {
    title: "Elephant Tech Directions",
    note: "Based directly on your reference icon: the elephant head kept intact, but simplified into cleaner negative space and a more modern AI-app silhouette.",
    items: [
      {
        variant: "elephantCore",
        title: "Elephant Core",
        tone: "Closest to reference",
        body: "The nearest translation of the attached icon, cleaned up for a sharper modern tech-app feel.",
        recommended: true,
      },
      {
        variant: "elephantAperture",
        title: "Elephant Aperture",
        tone: "Most AI-tech",
        body: "A more geometric forehead and trunk aperture, making the symbol feel closer to a modern AI product mark.",
      },
      {
        variant: "elephantSignal",
        title: "Elephant Signal",
        tone: "Most product-like",
        body: "Keeps the elephant head, then adds a small signal accent so it reads more like a contemporary software icon.",
        dark: true,
      },
      {
        variant: "elephantMono",
        title: "Elephant Mono",
        tone: "Cleanest small mark",
        body: "A one-colour reduction for favicon, toolbar, and compact UI placements.",
      },
      {
        variant: "elephantTile",
        title: "Elephant Tile",
        tone: "Best app icon",
        body: "The most app-ready version: a blue tile with the elephant reduced into a crisp icon system.",
        dark: true,
      },
    ],
  },
  {
    title: "Aperture Directions",
    note: "The first intelligence-led direction: focus, signal, and analytical clarity without literal finance cues.",
    items: [
      {
        variant: "aperturePrime",
        title: "Inference Aperture",
        tone: "Original favourite",
        body: "The open focus ring with a signal point. This was the first direction that felt like Dawo.",
        recommended: true,
      },
      {
        variant: "apertureOrbit",
        title: "Aperture Orbit",
        tone: "AI-native",
        body: "Offset arcs add a sense of reasoning in motion while staying compact.",
        dark: true,
      },
      {
        variant: "apertureLens",
        title: "Aperture Lens",
        tone: "Precise",
        body: "A sharper analytical variant with a subtle lens cue.",
      },
      {
        variant: "apertureGate",
        title: "Aperture Gate",
        tone: "Distinctive",
        body: "Symmetric gates opening around an answer point.",
        dark: true,
      },
      {
        variant: "apertureSignal",
        title: "Aperture Signal",
        tone: "Product-led",
        body: "The aperture resolving into a signal endpoint.",
      },
      {
        variant: "apertureTile",
        title: "Aperture Tile",
        tone: "App-ready",
        body: "The aperture idea inside a blue app tile.",
        dark: true,
      },
    ],
  },
  {
    title: "Tile System",
    note: "The app-icon exploration where the blue tile becomes both logo mark and product icon.",
    items: [
      {
        variant: "tilePrime",
        title: "Tile Prime",
        tone: "Best logo and icon",
        body: "The strongest tile candidate for logo lockups and app surfaces.",
        recommended: true,
      },
      {
        variant: "tileSoft",
        title: "Tile Soft Radius",
        tone: "Friendlier",
        body: "A softer square and calmer aperture.",
      },
      {
        variant: "tileOrbit",
        title: "Tile Orbit",
        tone: "Most AI-native",
        body: "A dark intelligence tile with motion in the aperture.",
        dark: true,
      },
      {
        variant: "tileLens",
        title: "Tile Lens",
        tone: "Research-led",
        body: "A subtle lens cue inside the tile.",
      },
      {
        variant: "tileSignal",
        title: "Tile Signal",
        tone: "Action-oriented",
        body: "The aperture resolving into a signal line.",
      },
      {
        variant: "tileMono",
        title: "Tile Mono",
        tone: "Smallest-safe tile",
        body: "A one-colour aperture tile for dense app surfaces.",
        dark: true,
      },
    ],
  },
  {
    title: "Simple Symbol Study",
    note: "Standalone marks inspired by compact AI brand symbols, including the previous Reasoning Knot restored.",
    items: [
      {
        variant: "foldedAperture",
        title: "Folded Aperture",
        tone: "Compact",
        body: "Folded forms around a quiet centre.",
      },
      {
        variant: "reasoningKnotOriginal",
        title: "Reasoning Knot Original",
        tone: "Restored",
        body: "The earlier organic knot: unique, more expressive, and now kept on the page.",
        recommended: true,
        dark: true,
      },
      {
        variant: "insightBloomOriginal",
        title: "Insight Bloom Original",
        tone: "Legacy",
        body: "The radial bloom that felt too close to app/photo/AI associations, kept for comparison.",
      },
      {
        variant: "quietAxis",
        title: "Quiet Axis",
        tone: "Sharp",
        body: "A minimal orientation mark.",
        dark: true,
      },
      {
        variant: "signalCurve",
        title: "Signal Curve",
        tone: "Product-led",
        body: "A reduced curve resolving into a signal point.",
      },
      {
        variant: "foldedMono",
        title: "Folded Mono",
        tone: "Small symbol",
        body: "The folded mark reduced to one colour.",
        dark: true,
      },
    ],
  },
  {
    title: "Knot And Insight Refinements",
    note: "The latest cleanup: less clumsy knots and non-flower replacements for Insight Bloom.",
    items: [
      {
        variant: "knotClean",
        title: "Reasoning Knot Clean",
        tone: "Cleaner knot",
        body: "A three-move knot with more air in the centre.",
      },
      {
        variant: "knotLoop",
        title: "Reasoning Knot Loop",
        tone: "Most deliberate",
        body: "A more structured interlock with fewer crossings.",
        dark: true,
      },
      {
        variant: "knotMono",
        title: "Reasoning Knot Mono",
        tone: "Smallest-safe knot",
        body: "A one-colour reduced knot.",
      },
      {
        variant: "insightFold",
        title: "Insight Fold",
        tone: "Bloom replacement",
        body: "A faceted insight mark instead of a flower.",
        dark: true,
      },
      {
        variant: "insightFacet",
        title: "Insight Facet",
        tone: "Sharper",
        body: "A crystalline intelligence mark.",
      },
      {
        variant: "insightMono",
        title: "Insight Fold Mono",
        tone: "Cleanest insight",
        body: "The insight fold reduced to one colour.",
        dark: true,
      },
    ],
  },
];

export default function BrandOptionsPage() {
  return (
    <main className="logoPage">
      <div className="logoFrame">
        <header className="logoHeader">
          <div>
            <h1>Dawo logo archive</h1>
            <p>All current logo directions kept in one place, including the restored previous Reasoning Knot, the aperture family, tile system, simple symbols, and latest refinements.</p>
          </div>
          <div className="brandTag">All options so far</div>
        </header>

        {sections.map((section) => (
          <section className="logoSection" key={section.title}>
            <div className="sectionHeader">
              <h2>{section.title}</h2>
              <p>{section.note}</p>
            </div>
            <div className="logoGrid">
              {section.items.map((option) => (
                <article className="logoCard" key={option.variant}>
                  <div className={`logoHero${option.dark ? " dark" : ""}`}>
                    <WordLogo variant={option.variant} reverse={option.dark} />
                    <ScaleRow variant={option.variant} reverse={option.dark} />
                  </div>
                  <div className="logoBody">
                    <div className="titleRow">
                      <h3>{option.title}</h3>
                      {option.recommended ? <span>Noted</span> : null}
                    </div>
                    <p className="tone">{option.tone}</p>
                    <p>{option.body}</p>
                  </div>
                </article>
              ))}
            </div>
          </section>
        ))}

        <aside className="recommendation">
          <p>
            <strong>Current note:</strong> the previous Reasoning Knot is restored and kept alongside every major direction so far, instead of replacing the other options.
          </p>
        </aside>
      </div>

      <style>{`
        .logoPage {
          min-height: 100vh;
          padding: 36px 0 56px;
          background:
            radial-gradient(720px 360px at 8% -12%, rgba(98, 201, 255, 0.2), transparent 58%),
            radial-gradient(760px 360px at 100% 2%, rgba(17, 131, 209, 0.12), transparent 58%),
            linear-gradient(180deg, #f7fbff 0%, #eef5fb 100%);
          color: ${INK};
        }

        .logoFrame {
          width: min(1260px, calc(100% - 40px));
          margin: 0 auto;
        }

        .logoHeader {
          display: flex;
          align-items: flex-end;
          justify-content: space-between;
          gap: 24px;
          margin-bottom: 28px;
        }

        .logoHeader h1 {
          margin: 0 0 8px;
          font-size: 3.7rem;
          line-height: 0.98;
          letter-spacing: 0;
          font-weight: 820;
        }

        .logoHeader p,
        .sectionHeader p,
        .logoBody p,
        .recommendation p {
          margin: 0;
          color: ${MUTED};
          line-height: 1.55;
        }

        .logoHeader p {
          max-width: 780px;
        }

        .brandTag {
          display: inline-flex;
          align-items: center;
          padding: 8px 10px;
          border: 1px solid rgba(17, 131, 209, 0.24);
          border-radius: 999px;
          background: rgba(255, 255, 255, 0.72);
          color: #0a6baf;
          font-size: 0.78rem;
          font-weight: 750;
          letter-spacing: 0;
          text-transform: uppercase;
          white-space: nowrap;
        }

        .logoSection {
          margin-top: 30px;
        }

        .sectionHeader {
          display: flex;
          align-items: flex-end;
          justify-content: space-between;
          gap: 18px;
          margin-bottom: 12px;
        }

        .sectionHeader h2 {
          margin: 0;
          font-size: 1.35rem;
          line-height: 1.1;
          letter-spacing: 0;
          font-weight: 820;
        }

        .sectionHeader p {
          max-width: 660px;
          text-align: right;
        }

        .logoGrid {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 18px;
        }

        .logoCard,
        .recommendation {
          border: 1px solid rgba(17, 131, 209, 0.2);
          border-radius: 8px;
          background: rgba(255, 255, 255, 0.9);
          box-shadow: 0 24px 70px -42px rgba(11, 18, 32, 0.45), 0 2px 8px rgba(11, 18, 32, 0.06);
          overflow: hidden;
        }

        .logoHero {
          min-height: 250px;
          display: grid;
          align-content: center;
          justify-items: center;
          gap: 20px;
          padding: 28px 20px;
          background:
            linear-gradient(rgba(11, 18, 32, 0.03) 1px, transparent 1px),
            linear-gradient(90deg, rgba(11, 18, 32, 0.03) 1px, transparent 1px),
            linear-gradient(180deg, rgba(255, 255, 255, 0.96), rgba(248, 251, 255, 0.72));
          background-size: 28px 28px, 28px 28px, auto;
        }

        .logoHero.dark {
          background:
            radial-gradient(460px 240px at 20% 0%, rgba(17, 131, 209, 0.38), transparent 62%),
            radial-gradient(360px 220px at 92% 100%, rgba(98, 201, 255, 0.14), transparent 60%),
            linear-gradient(145deg, #08101d, #0e1726 68%, #111d2e);
        }

        .wordLogo {
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 16px;
          max-width: 100%;
        }

        .wordLogo > svg {
          width: 96px;
          height: 96px;
          flex: 0 0 auto;
        }

        .wordText {
          color: ${INK};
          font-family: Inter, ui-sans-serif, system-ui, sans-serif;
          font-size: 48px;
          font-weight: 820;
          line-height: 1;
          letter-spacing: 0;
        }

        .wordText.reverse {
          color: ${PAPER};
        }

        .scaleRow {
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 12px;
          width: min(100%, 340px);
          min-height: 72px;
        }

        .symbolSlot {
          display: grid;
          place-items: center;
          flex: 0 0 auto;
        }

        .symbolSlot.large {
          width: 70px;
          height: 70px;
        }

        .symbolSlot.medium {
          width: 48px;
          height: 48px;
        }

        .symbolSlot.small {
          width: 30px;
          height: 30px;
        }

        .navPill {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          min-width: 102px;
          height: 38px;
          padding: 0 12px 0 8px;
          border: 1px solid rgba(17, 131, 209, 0.18);
          border-radius: 999px;
          background: rgba(255, 255, 255, 0.82);
          color: ${INK};
          font-size: 0.86rem;
          font-weight: 780;
        }

        .logoHero.dark .navPill {
          border-color: rgba(248, 251, 255, 0.14);
          background: rgba(248, 251, 255, 0.08);
          color: ${PAPER};
        }

        .logoBody {
          min-height: 178px;
          padding: 18px 20px 20px;
          border-top: 1px solid rgba(17, 131, 209, 0.13);
        }

        .titleRow {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
          margin-bottom: 4px;
        }

        .titleRow h3 {
          margin: 0;
          font-size: 1rem;
          letter-spacing: 0;
          font-weight: 800;
        }

        .titleRow span {
          padding: 5px 8px;
          border-radius: 999px;
          background: rgba(17, 131, 209, 0.1);
          color: #0a6baf;
          font-size: 0.68rem;
          font-weight: 800;
          letter-spacing: 0;
          text-transform: uppercase;
        }

        .tone {
          color: #0a6baf !important;
          font-size: 0.76rem;
          font-weight: 800;
          letter-spacing: 0;
          text-transform: uppercase;
          margin-bottom: 8px !important;
        }

        .recommendation {
          margin-top: 24px;
          padding: 18px 20px;
        }

        .recommendation strong {
          color: ${INK};
        }

        @media (max-width: 1100px) {
          .logoGrid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
          }
        }

        @media (max-width: 820px) {
          .logoPage {
            padding-top: 24px;
          }

          .logoFrame {
            width: min(100% - 28px, 1180px);
          }

          .logoHeader,
          .sectionHeader {
            align-items: flex-start;
            flex-direction: column;
          }

          .logoHeader h1 {
            font-size: 2rem;
          }

          .sectionHeader p {
            text-align: left;
          }

          .logoGrid {
            grid-template-columns: 1fr;
          }

          .logoHero {
            min-height: 270px;
            padding: 28px 18px;
          }

          .wordLogo {
            gap: 14px;
          }

          .wordText {
            font-size: 46px;
          }
        }

        @media (max-width: 420px) {
          .wordLogo {
            flex-direction: column;
          }

          .wordText {
            font-size: 40px;
          }

          .scaleRow {
            gap: 8px;
          }

          .navPill {
            min-width: auto;
            padding-right: 10px;
          }
        }
      `}</style>
    </main>
  );
}
