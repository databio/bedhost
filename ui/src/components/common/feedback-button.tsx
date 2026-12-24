// The "Send feedback" button and its dialog, shown only when the server takes notes (`feedback` in /service-info).
// Built from telltale's examples/web-react/FeedbackDialog with this site's own modal and fields. BEDbase has no
// sign-in, so the sender may leave a contact.
import { FormEvent, useId, useState } from 'react';
import { Modal } from 'react-bootstrap';
import toast from 'react-hot-toast';
import { useServiceInfo } from '../../queries/useServiceInfo';
import { sendFeedback } from '../../telltale';

const CATEGORIES = [
  ['bug', 'Something is broken'],
  ['idea', 'Idea'],
  ['question', 'Question'],
  ['other', 'Other'],
] as const;

type Category = (typeof CATEGORIES)[number][0] | '';

// Telltale leaves the wording to the app: it rejects with the HTTP status.
const whyNotSent = (err: unknown): string => {
  const status = (err as { status?: number } | null)?.status;
  if (status === 404 || status === 405) return 'This server does not take feedback.';
  if (status === 429) return 'Too many notes for now. Please try again later.';
  return 'That did not send. Please try again.';
};

type Props = {
  label?: string;
  className?: string;
};

export const FeedbackButton = ({ label = 'Send feedback', className = 'btn btn-sm btn-outline-primary' }: Props) => {
  const id = useId();
  const { data } = useServiceInfo();
  const [show, setShow] = useState(false);
  const [text, setText] = useState('');
  const [category, setCategory] = useState<Category>('');
  const [contact, setContact] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!data?.feedback) return null;

  const open = () => {
    setError(null);
    setShow(true);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (sending || !text.trim()) return;
    setSending(true);
    setError(null);
    try {
      await sendFeedback({
        text: text.trim(),
        category: category || undefined,
        contact: contact.trim() || undefined,
      });
      setText('');
      setCategory('');
      setContact('');
      setShow(false);
      toast.success('Thanks, your note was sent.');
    } catch (err) {
      setError(whyNotSent(err));
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <button type="button" className={className} aria-haspopup="dialog" onClick={open}>
        {label}
      </button>
      <Modal animation={false} show={show} onHide={() => setShow(false)} aria-labelledby={`${id}-title`} centered>
        <form onSubmit={submit}>
          <Modal.Header closeButton>
            <h1 id={`${id}-title`} className="fs-5 mb-0 fw-semibold">
              Send feedback
            </h1>
          </Modal.Header>
          <Modal.Body>
            <label className="form-label" htmlFor={`${id}-text`}>
              What went wrong, or what would help?
            </label>
            <textarea
              id={`${id}-text`}
              className="form-control mb-3"
              rows={6}
              maxLength={4000}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <label className="form-label" htmlFor={`${id}-category`}>
              Type (optional)
            </label>
            <select
              id={`${id}-category`}
              className="form-select mb-3"
              value={category}
              onChange={(e) => setCategory(e.target.value as Category)}
            >
              <option value="">Choose one</option>
              {CATEGORIES.map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
            <label className="form-label" htmlFor={`${id}-contact`}>
              How can we reach you? (optional)
            </label>
            <input
              id={`${id}-contact`}
              className="form-control"
              type="text"
              maxLength={200}
              value={contact}
              onChange={(e) => setContact(e.target.value)}
            />
            {error && (
              <p className="text-danger mt-3 mb-0" role="alert">
                {error}
              </p>
            )}
          </Modal.Body>
          <Modal.Footer>
            <button type="button" className="btn btn-outline-secondary" onClick={() => setShow(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={sending || !text.trim()}>
              {sending ? 'Sending...' : 'Send'}
            </button>
          </Modal.Footer>
        </form>
      </Modal>
    </>
  );
};
