// Decorative background of the sign-in page: a hand-drawn style construction site in the brand
// colours (a tower crane whose hook swings with a beam, scaffolding with a waving worker, a
// mixer truck with a turning drum, drifting clouds and floating confetti). Purely visual
// (aria-hidden). Plain SVG + CSS animations (src/styles/auth/login.css), which stop when the
// device asks for reduced motion.

const LINE = "var(--brand)";
const ACCENT = "var(--brand-yellow)";
const MID = "var(--brand-mid)";

function Cloud({ x, y, scale = 1, className }: { x: number; y: number; scale?: number; className: string }) {
  return (
    <g className={className}>
      <path
        transform={`translate(${x} ${y}) scale(${scale})`}
        d="M0 40 C-6 22 14 10 28 18 C32 -2 66 -6 76 14 C90 4 112 14 108 32 C124 34 126 52 110 54 L6 54 C-8 54 -10 42 0 40 Z"
        fill="#fff"
        stroke={MID}
        strokeWidth={3 / scale}
      />
    </g>
  );
}

export default function LoginScene() {
  return (
    <svg className="login-scene" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMax slice" aria-hidden="true" focusable="false">
      <g fill="none" stroke={LINE} strokeLinecap="round" strokeLinejoin="round" strokeWidth="3">
        {/* Clouds */}
        <Cloud x={120} y={110} className="ls-cloud ls-cloud-a" />
        <Cloud x={620} y={60} scale={0.8} className="ls-cloud ls-cloud-b" />
        <Cloud x={1380} y={300} scale={0.9} className="ls-cloud ls-cloud-a" />

        {/* Ground */}
        <path d="M0 842 H1600" strokeDasharray="2 14" strokeWidth="4" />

        {/* Scaffolding with a worker on top */}
        <g>
          <path d="M140 842 V540 M290 842 V540 M130 540 H300 M130 615 H300 M130 690 H300 M130 765 H300 M130 842 H300" />
          <path d="M140 540 L290 615 M290 540 L140 615 M140 615 L290 690 M290 615 L140 690 M140 690 L290 765 M290 690 L140 765 M140 765 L290 842 M290 765 L140 842" strokeWidth="2" opacity="0.7" />
          <g transform="translate(215 540)">
            <path d="M0 -10 V-45 M0 -10 L-10 0 M0 -10 L10 0 M0 -38 L-14 -24" />
            <g className="ls-wave"><path d="M0 -38 L16 -56" /></g>
            <circle cx="0" cy="-54" r="8" fill="#fff" />
            <path d="M-11 -58 A11 9 0 0 1 11 -58 Z" fill={ACCENT} />
          </g>
        </g>

        {/* Tower crane */}
        <g>
          <path d="M1180 830 V215 M1230 830 V215" />
          <path d="M1180 830 L1230 780 L1180 730 L1230 680 L1180 630 L1230 580 L1180 530 L1230 480 L1180 430 L1230 380 L1180 330 L1230 280 L1180 230" strokeWidth="2" />
          <rect x="1150" y="830" width="110" height="14" fill={ACCENT} />
          <path d="M860 170 H1440 M860 195 H1440 M860 170 V195 M1440 170 V195" />
          <path d="M860 195 L885 170 L910 195 L935 170 L960 195 L985 170 L1010 195 L1035 170 L1060 195 L1085 170 L1110 195 L1135 170 L1160 195 M1250 195 L1275 170 L1300 195 L1325 170 L1350 195 L1375 170 L1400 195 L1425 170 L1440 185" strokeWidth="2" />
          <path d="M1205 100 L870 170 M1205 100 L1430 170 M1180 170 L1205 100 L1230 170" />
          <rect x="1170" y="195" width="70" height="44" rx="4" fill="#fff" />
          <rect x="1182" y="204" width="22" height="18" fill={ACCENT} />
          <rect x="1380" y="195" width="52" height="36" fill={ACCENT} />
          <circle cx="1205" cy="100" r="6" fill={ACCENT} />
          {/* Trolley, cable, hook and the beam it lifts (swings) */}
          <rect x="976" y="195" width="34" height="10" fill="#fff" />
          <g className="ls-hook">
            <path d="M993 205 V430" strokeWidth="2.5" />
            <path d="M985 430 h16 v10 a8 8 0 1 1 -16 0 z" fill={ACCENT} />
            <path d="M993 448 L940 478 M993 448 L1046 478" strokeWidth="2" />
            <rect x="900" y="478" width="186" height="18" fill={ACCENT} />
            <path d="M900 487 H1086" strokeWidth="2" />
          </g>
        </g>

        {/* Mixer truck */}
        <g transform="translate(1265 742)">
          <path d="M10 70 H260 V56 H10 Z" fill="#fff" />
          <path d="M200 56 V8 H240 L262 34 V56" fill="#fff" />
          <path d="M210 16 H236 L250 34 H210 Z" fill={ACCENT} />
          <g className="ls-drum">
            <ellipse cx="100" cy="28" rx="86" ry="32" fill="#fff" />
            <path d="M40 4 L70 54 M90 -3 L120 58 M140 2 L166 48" strokeWidth="2.5" />
          </g>
          <circle cx="50" cy="78" r="16" fill="#fff" />
          <circle cx="140" cy="78" r="16" fill="#fff" />
          <circle cx="225" cy="78" r="16" fill="#fff" />
          <circle cx="50" cy="78" r="5" fill={LINE} />
          <circle cx="140" cy="78" r="5" fill={LINE} />
          <circle cx="225" cy="78" r="5" fill={LINE} />
        </g>

        {/* Worker with a hard hat beside the truck */}
        <g transform="translate(1560 842)">
          <path d="M0 0 L6 -26 L12 0 M6 -26 V-58 M6 -50 L-8 -36 M6 -50 L22 -64" />
          <circle cx="6" cy="-66" r="8" fill="#fff" />
          <path d="M-5 -70 A11 9 0 0 1 17 -70 Z" fill={ACCENT} />
        </g>
      </g>

      {/* Confetti */}
      <g className="ls-confetti" fill={ACCENT} stroke={LINE} strokeWidth="2">
        <circle cx="420" cy="220" r="5" />
        <path d="M520 400 l10 -4 l-2 10 z" />
        <circle cx="760" cy="640" r="5" fill="none" />
        <path d="M380 470 h14" fill="none" />
        <circle cx="1080" cy="600" r="5" />
        <path d="M1500 140 l10 -4 l-2 10 z" />
        <path d="M80 360 h14" fill="none" />
        <circle cx="1460" cy="520" r="5" fill="none" />
        <path d="M640 760 l10 -4 l-2 10 z" />
        <circle cx="300" cy="300" r="4" />
      </g>
    </svg>
  );
}
