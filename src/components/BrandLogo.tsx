// The site logo. Its colour comes from CSS (currentColor): the artwork is
// public/images/logo-mark.png used as a mask (the same shape as the original, which is kept as
// public/images/LOGO.png; dark parts solid, white details see-through). Styles: .brand-mark in
// src/styles/components.css.
// - "tile": on a dark background (both sidebars, the phone drawer): the banner's dark green
//   artwork on the banner's cream, in a rounded tile.
// - "plain": on a light background (the sign-in page): the dark green artwork, no tile.
export default function BrandLogo({ variant = "plain" }: { variant?: "tile" | "plain" }) {
  return (
    <span className={`brand-mark brand-mark-${variant}`} role="img" aria-label="Construction System logo">
      <span className="brand-mark-art" aria-hidden="true" />
    </span>
  );
}
