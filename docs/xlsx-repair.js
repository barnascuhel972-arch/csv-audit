/* Repair mojibake inside an .xlsx workbook, in the browser.
 *
 * An .xlsx is a ZIP of XML parts; text lives in xl/sharedStrings.xml and in
 * inline strings inside the sheets. If the decoder was wrong before the data
 * reached Excel, the cell values themselves are mojibake, so repairing those
 * string tables is enough.
 *
 * No libraries: ZIP central directory is parsed by hand, entries are inflated
 * with DecompressionStream('deflate-raw'), and the workbook is written back as
 * a ZIP with stored (uncompressed) entries, which Excel accepts.
 */
(function (global) {
  'use strict';

  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
      t[n] = c >>> 0;
    }
    return t;
  })();

  function crc32(bytes) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  function u16(b, o) { return b[o] | (b[o + 1] << 8); }
  function u32(b, o) { return (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0; }

  function readZip(bytes) {
    // find End Of Central Directory
    let eocd = -1;
    for (let i = bytes.length - 22; i >= 0 && i > bytes.length - 66000; i--) {
      if (bytes[i] === 0x50 && bytes[i + 1] === 0x4B && bytes[i + 2] === 0x05 && bytes[i + 3] === 0x06) { eocd = i; break; }
    }
    if (eocd < 0) throw new Error('not a zip');
    const count = u16(bytes, eocd + 10);
    let off = u32(bytes, eocd + 16);
    const entries = [];
    for (let i = 0; i < count; i++) {
      if (u32(bytes, off) !== 0x02014b50) throw new Error('bad central directory');
      const method = u16(bytes, off + 10);
      const csize = u32(bytes, off + 20);
      const usize = u32(bytes, off + 24);
      const nameLen = u16(bytes, off + 28);
      const extraLen = u16(bytes, off + 30);
      const commentLen = u16(bytes, off + 32);
      const localOff = u32(bytes, off + 42);
      const name = new TextDecoder('utf-8').decode(bytes.subarray(off + 46, off + 46 + nameLen));
      entries.push({ name, method, csize, usize, localOff });
      off += 46 + nameLen + extraLen + commentLen;
    }
    return entries;
  }

  async function readEntry(bytes, entry) {
    const o = entry.localOff;
    if (u32(bytes, o) !== 0x04034b50) throw new Error('bad local header');
    const nameLen = u16(bytes, o + 26);
    const extraLen = u16(bytes, o + 28);
    const start = o + 30 + nameLen + extraLen;
    const raw = bytes.subarray(start, start + entry.csize);
    if (entry.method === 0) return raw;
    if (entry.method === 8) {
      const ds = new DecompressionStream('deflate-raw');
      const out = new Response(new Blob([raw]).stream().pipeThrough(ds));
      return new Uint8Array(await out.arrayBuffer());
    }
    throw new Error('unsupported compression ' + entry.method);
  }

  function writeZip(files) {
    const enc = new TextEncoder();
    const chunks = [];
    const central = [];
    let offset = 0;
    for (const f of files) {
      const nameBytes = enc.encode(f.name);
      const crc = crc32(f.data);
      const local = new Uint8Array(30 + nameBytes.length);
      const dv = new DataView(local.buffer);
      dv.setUint32(0, 0x04034b50, true);
      dv.setUint16(4, 20, true);       // version needed
      dv.setUint16(6, 0x0800, true);   // UTF-8 names
      dv.setUint16(8, 0, true);        // stored
      dv.setUint16(10, 0, true); dv.setUint16(12, 0, true);
      dv.setUint32(14, crc, true);
      dv.setUint32(18, f.data.length, true);
      dv.setUint32(22, f.data.length, true);
      dv.setUint16(26, nameBytes.length, true);
      dv.setUint16(28, 0, true);
      local.set(nameBytes, 30);
      chunks.push(local, f.data);

      const cd = new Uint8Array(46 + nameBytes.length);
      const cv = new DataView(cd.buffer);
      cv.setUint32(0, 0x02014b50, true);
      cv.setUint16(4, 20, true); cv.setUint16(6, 20, true);
      cv.setUint16(8, 0x0800, true);
      cv.setUint16(10, 0, true);
      cv.setUint16(12, 0, true); cv.setUint16(14, 0, true);
      cv.setUint32(16, crc, true);
      cv.setUint32(20, f.data.length, true);
      cv.setUint32(24, f.data.length, true);
      cv.setUint16(28, nameBytes.length, true);
      cv.setUint32(42, offset, true);
      cd.set(nameBytes, 46);
      central.push(cd);
      offset += local.length + f.data.length;
    }
    const cdSize = central.reduce((n, c) => n + c.length, 0);
    const eocd = new Uint8Array(22);
    const ev = new DataView(eocd.buffer);
    ev.setUint32(0, 0x06054b50, true);
    ev.setUint16(8, files.length, true);
    ev.setUint16(10, files.length, true);
    ev.setUint32(12, cdSize, true);
    ev.setUint32(16, offset, true);
    const total = offset + cdSize + 22;
    const out = new Uint8Array(total);
    let p = 0;
    for (const c of chunks) { out.set(c, p); p += c.length; }
    for (const c of central) { out.set(c, p); p += c.length; }
    out.set(eocd, p);
    return out;
  }

  const XML_ESC = { '&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&apos;': "'" };
  function unescapeXml(s) {
    return s.replace(/&(amp|lt|gt|quot|apos);/g, m => XML_ESC[m]);
  }
  function escapeXml(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  // Text runs inside <t> elements; one repair decision is made for the whole part.
  function repairXmlText(xml, repairText) {
    let changed = 0;
    const out = xml.replace(/(<t[^>]*>)([^<]*)(<\/t>)/g, (m, open, body, close) => {
      const plain = unescapeXml(body);
      const fixed = repairText(plain);
      if (fixed !== plain) { changed++; return open + escapeXml(fixed) + close; }
      return m;
    });
    return { xml: out, changed };
  }

  async function repairXlsx(bytes, repairText, scoreText) {
    const entries = readZip(bytes);
    const parts = [];
    let totalChanged = 0;
    let sampleBefore = null, sampleAfter = null;
    for (const e of entries) {
      const data = await readEntry(bytes, e);
      const isStringPart = e.name === 'xl/sharedStrings.xml' ||
        (e.name.startsWith('xl/worksheets/') && e.name.endsWith('.xml'));
      if (!isStringPart) { parts.push({ name: e.name, data }); continue; }
      const xml = new TextDecoder('utf-8').decode(data);
      const beforeScore = typeof scoreText === 'function' ? scoreText(xml).score : 0;
      const res = repairXmlText(xml, repairText);
      if (res.changed && sampleBefore === null) {
        const m = xml.match(/<t[^>]*>([^<]*)<\/t>/);
        const m2 = res.xml.match(/<t[^>]*>([^<]*)<\/t>/);
        if (m && m2) { sampleBefore = unescapeXml(m[1]); sampleAfter = unescapeXml(m2[1]); }
      }
      totalChanged += res.changed;
      parts.push({ name: e.name, data: new TextEncoder().encode(res.xml) });
    }
    return { bytes: writeZip(parts), changed: totalChanged, sampleBefore, sampleAfter };
  }

  global.MojibakeXlsx = { repairXlsx, readZip, writeZip, crc32, __readEntry: readEntry };
})(window);
