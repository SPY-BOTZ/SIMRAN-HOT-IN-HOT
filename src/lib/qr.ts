import QRCode from 'qrcode';

export function buildUpiPayUri(upiId: string, amount?: number, note?: string): string {
  if (!upiId.trim()) return '';
  const params = new URLSearchParams({
    pa: upiId.trim(),
    pn: 'HOT IN HOT VIDEO',
    cu: 'INR',
  });
  if (amount && amount > 0) {
    params.set('am', String(amount));
  }
  if (note) {
    params.set('tn', note.slice(0, 50));
  }
  return `upi://pay?${params.toString()}`;
}

export function normalizeQrImageUrl(rawUrl?: string): string {
  const trimmed = String(rawUrl || '').trim();
  if (!trimmed) return '';

  // Direct data URLs or local assets
  if (trimmed.startsWith('data:image/') || trimmed.startsWith('/')) {
    return trimmed;
  }

  // Raw UPI URI should be rendered via QRCode.toDataURL instead of <img src="upi://...">
  if (/^upi:\/\//i.test(trimmed)) {
    return '';
  }

  // Convert Google Drive sharing/view links into reliable direct thumbnail URLs
  const driveFileMatch = trimmed.match(/drive\.google\.com\/file\/d\/([^/?#]+)/i);
  if (driveFileMatch) {
    return `https://drive.google.com/thumbnail?id=${driveFileMatch[1]}&sz=w600`;
  }
  const driveIdParamMatch = trimmed.match(/drive\.google\.com\/(?:open|uc)\?[^#]*\bid=([^&#]+)/i);
  if (driveIdParamMatch) {
    return `https://drive.google.com/thumbnail?id=${driveIdParamMatch[1]}&sz=w600`;
  }

  // Convert Dropbox share URLs to raw image delivery
  if (/dropbox\.com\//i.test(trimmed)) {
    return trimmed.replace(/[?&]dl=[01]/i, '').replace(/#.*$/, '') + (trimmed.includes('?') ? '&raw=1' : '?raw=1');
  }

  // Convert GitHub blob URLs to raw image URLs
  const ghBlobMatch = trimmed.match(/^https?:\/\/github\.com\/([^/]+)\/([^/]+)\/blob\/(.+)$/i);
  if (ghBlobMatch) {
    return `https://raw.githubusercontent.com/${ghBlobMatch[1]}/${ghBlobMatch[2]}/${ghBlobMatch[3]}`;
  }

  // Ignore non-image web pages like t.me links so we fall back cleanly to generated UPI QR
  if (/^https?:\/\/(?:t\.me|telegram\.me)\//i.test(trimmed)) {
    return '';
  }

  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }

  return '';
}

export async function generateQrFromUri(uri: string): Promise<string> {
  if (!uri.trim()) return '';
  return QRCode.toDataURL(uri.trim(), {
    width: 260,
    margin: 2,
    color: {
      dark: '#09090b',
      light: '#ffffff',
    },
  });
}

export async function generateUpiQrDataUrl(upiId: string, amount?: number, note?: string): Promise<string> {
  const upiUri = buildUpiPayUri(upiId, amount, note);
  if (!upiUri) return '';
  return generateQrFromUri(upiUri);
}
