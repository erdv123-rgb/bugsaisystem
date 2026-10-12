import Image from "next/image";

// The site logo (public/images/LOGO.png), shown at the top-left of every page header.
// width/height are the file's intrinsic size and only set the aspect ratio; the
// displayed size comes from .brand-logo in src/styles/components.css.
export default function BrandLogo() {
  return (
    <Image
      className="brand-logo"
      src="/images/LOGO.png"
      alt="Construction System logo"
      width={404}
      height={618}
      loading="eager"
    />
  );
}
