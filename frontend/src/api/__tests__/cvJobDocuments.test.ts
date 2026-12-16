import { afterEach, expect, it, vi } from 'vitest';
import { deleteCvDocument, fetchCvDocuments, getCvDocumentUrl, uploadCvDocument } from '../cvJobDocuments';

afterEach(() => vi.unstubAllGlobals());

const document = {
  id: 'synthetic-document', docKind: 'cv', filename: 'synthetic.pdf',
  contentType: 'application/pdf', sizeBytes: 4, uploadedAt: null,
};
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json' },
});
const file = () => new File(['%PDF'], 'synthetic.pdf', { type: 'application/pdf' });

it('uploads multipart once with the session cookie and leaves the boundary to the browser', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(json(document, 201));
  vi.stubGlobal('fetch', fetch);
  const upload = file();
  await expect(uploadCvDocument('apprenticeship', '41', 'cv', upload)).resolves.toEqual(document);
  expect(fetch).toHaveBeenCalledTimes(1);
  const [url, options] = fetch.mock.calls[0];
  expect(url).toBe('/enrolment_api/wizard/apprenticeship/41/cv-documents/');
  expect(options.credentials).toBe('include');
  expect(options.method).toBe('POST');
  expect(options.headers).toBeUndefined();
  expect(options.body.get('file')).toMatchObject({ name: upload.name, type: upload.type, size: upload.size });
  expect(options.body.get('doc_kind')).toBe('cv');
});

it.each([
  [500, '<!DOCTYPE html><html>private debug content</html>'],
  [502, 'Bad Gateway'],
  [413, '<html>Request too large</html>'],
  [503, ''],
])('reports a safe HTTP error for a non-JSON %s response without exposing the body', async (status, body) => {
  const fetch = vi.fn().mockResolvedValueOnce(new Response(body, { status }));
  vi.stubGlobal('fetch', fetch);
  await expect(uploadCvDocument('apprenticeship', '41', 'cv', file())).rejects.toThrow(`Request failed (${status})`);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('preserves a JSON server validation message', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json({ error: 'The file did not pass the security scan and was not stored.' }, 422)));
  await expect(uploadCvDocument('apprenticeship', '41', 'cv', file())).rejects.toThrow('The file did not pass the security scan');
});

it('does not expose an error object as a meaningless message', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json({ error: { internal: 'private' } }, 500)));
  await expect(fetchCvDocuments('apprenticeship', '41')).rejects.toThrow('Request failed (500)');
});

it.each(['<!DOCTYPE html><html>unexpected page</html>', ''])('rejects a malformed successful response', async (body) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(body, { status: 200 })));
  await expect(uploadCvDocument('apprenticeship', '41', 'cv', file())).rejects.toThrow('The server returned an unexpected response.');
});

it('preserves list, scoped download and delete behaviour', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(json({ results: [document] }))
    .mockResolvedValueOnce(json({ url: 'https://storage.example.test/synthetic' }))
    .mockResolvedValueOnce(json({ deleted: true }));
  vi.stubGlobal('fetch', fetch);
  await expect(fetchCvDocuments('apprenticeship', '41')).resolves.toEqual([document]);
  await expect(getCvDocumentUrl('apprenticeship', '41', document.id)).resolves.toBe('https://storage.example.test/synthetic');
  await expect(deleteCvDocument('apprenticeship', '41', document.id)).resolves.toBeUndefined();
  expect(fetch.mock.calls[1][0]).toBe('/enrolment_api/wizard/apprenticeship/41/cv-documents/synthetic-document/download/');
  expect(fetch.mock.calls[2][0]).toBe('/enrolment_api/wizard/apprenticeship/41/cv-documents/synthetic-document/');
  expect(fetch.mock.calls[2][1].method).toBe('DELETE');
});

it('reports an unreachable backend without retrying the upload', async () => {
  const fetch = vi.fn().mockRejectedValueOnce(new TypeError('network'));
  vi.stubGlobal('fetch', fetch);
  await expect(uploadCvDocument('apprenticeship', '41', 'cv', file())).rejects.toThrow('Could not reach the server');
  expect(fetch).toHaveBeenCalledTimes(1);
});
