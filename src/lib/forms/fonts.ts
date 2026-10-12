import { Nunito } from "next/font/google";

// The official ECO forms are typeset in Nunito; values placed on them use the same font.
// next/font self-hosts it, so the browser never contacts Google.
export const nunito = Nunito({ subsets: ["latin"], weight: ["300", "400", "600", "700", "800"], style: ["normal", "italic"], variable: "--font-nunito" });
