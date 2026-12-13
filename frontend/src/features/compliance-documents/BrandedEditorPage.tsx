import assets from './brandingAssets.json';
import { BRAND_WAVES, BRANDED_PURPLE } from './brandedPurpleTheme';
import { headerLogoGeometry, PDF_HEADER, usesKbcLogo } from './documentHeader';
import type { LearningProviderSnapshot } from './types';

/** Page furniture stays outside contentEditable and never enters saved blocks. */
export function BrandedEditorPage({ page, total, historical = false, provider }: {
  page: number; total: number; historical?: boolean; provider?: LearningProviderSnapshot;
}) {
  const rgb = (colour: readonly number[]) => `rgb(${colour.join(',')})`;
  return <div className="document-branded-furniture" data-testid="branded-page-furniture">
    <svg className="document-branded-top" viewBox="0 0 210 13" aria-hidden="true">{BRAND_WAVES.slice(0, 4).map((wave, i) => <path key={i} d={wave.path} fill={rgb(wave.colour)} />)}</svg>
    {(['kbcDeepPurple', 'dfe'] as const).map(name => {
      const current = headerLogoGeometry(name);
      if (provider && name === 'kbcDeepPurple' && (provider.logo || !usesKbcLogo(provider.name))) {
        const position = { left: `${PDF_HEADER.left}mm`, top: `${PDF_HEADER.top}mm` };
        return provider.logo ? <img key={name} draggable={false} alt={provider.name} src={provider.logo}
          style={{ ...position, width: '39.6mm', height: '18mm', objectFit: 'contain' }} />
          : <strong key={name} className="absolute max-w-[100mm] text-sm text-violet-900" style={position}>{provider.name}</strong>;
      }
      // Existing v3 draft presentations retain their saved first/later layout.
      const source = historical && name === 'kbcDeepPurple' ? 'kbc' : name;
      const first = page === 1, width = name === 'dfe' ? first ? 37 : 24 : first ? 47 : 30;
      const geometry = historical ? { x: name === 'dfe' ? first ? 164 : 176 : 10, y: name === 'dfe' ? first ? -5 : -4 : first ? 2 : 0, width, height: width * assets[source].height / assets[source].width } : current;
      return <img key={name} draggable={false} alt={name === 'dfe' ? 'Department for Education' : 'Kent Business College'} src={assets[source].data}
        style={{ left: `${geometry.x}mm`, top: `${geometry.y}mm`, width: `${geometry.width}mm`, height: `${geometry.height}mm` }} />;
    })}
    <svg className="document-branded-bottom" viewBox="0 273 210 24" aria-hidden="true">{BRAND_WAVES.slice(4).map((wave, i) => <path key={i} d={wave.path} fill={rgb(wave.colour)} />)}</svg>
    <span className="document-branded-footer-line" style={{ background: rgb(BRANDED_PURPLE.accent) }} />
    <span className="document-branded-page-number" aria-label={`Editor page ${page} of ${total}`} style={{ background: rgb(BRANDED_PURPLE.secondary) }}>Page {page} of {total}</span>
  </div>;
}
