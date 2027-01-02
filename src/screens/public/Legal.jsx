import { Link } from 'react-router-dom';
import { Mail, Clock, MapPin, Phone, Building2 } from 'lucide-react';
import { useTitle } from '../../lib/useTitle';
import PublicLayout, { SUPPORT_EMAIL, SUPPORT_HOURS } from './PublicLayout';
import { SITE } from '../../lib/site';

const L = SITE.legal;

const UPDATED = '2 Jan 2027';
const Email = ({ subject }) => (
  <a href={`mailto:${SUPPORT_EMAIL}${subject ? `?subject=${encodeURIComponent(subject)}` : ''}`}>{SUPPORT_EMAIL}</a>
);

const PAGES = {
  privacy: {
    title: 'Privacy policy',
    intro: 'This policy explains what personal data BidBharo collects, why, how long we keep it, and how you can see, correct or delete it. It follows the Digital Personal Data Protection Act, 2023 (DPDP Act).',
    sections: [
      {
        h: 'Who we are',
        body: (
          <p>
            BidBharo is the data fiduciary for the personal data described here: we decide why and how it is processed. For any privacy question, write to <Email subject="Privacy" />.
          </p>
        ),
      },
      {
        h: 'What we collect',
        body: (
          <ul>
            <li><strong>Account details:</strong> your name, email address, company name, and phone number if you give it.</li>
            <li><strong>Company documents you upload:</strong> registration and identity papers (PAN, GST, Udyam, contractor registration), financial documents (ITRs, balance sheets, solvency certificates), work orders and completion certificates, certifications, and your letterhead.</li>
            <li><strong>Tender documents you upload</strong> and the results we produce from them: summaries, eligibility checks, answers and bid files.</li>
            <li><strong>Payment records:</strong> what you bought, the amount, and the payment reference. Card, UPI and bank details are handled by our payment partner, Razorpay. We never see or store your card number or UPI PIN.</li>
            <li><strong>Technical data:</strong> IP address, browser and device type, and sign-in times, used for security and to limit the free tender read to one per device per day.</li>
          </ul>
        ),
      },
      {
        h: 'Why we use it',
        body: (
          <ul>
            <li>To read your tenders, check eligibility against your company papers, answer your questions and prepare your bid files.</li>
            <li>To run your account: sign-in, credits, invoices and support.</li>
            <li>To keep the service secure and stop misuse.</li>
            <li>To send emails about your account and your tenders. We send product updates and tender tips only if you tick the box for them, and you can stop them any time.</li>
          </ul>
        ),
      },
      {
        h: 'Who else processes it',
        body: (
          <>
            <p>We don’t sell your data or share your documents with other bidders or buyers. We use these service providers, only to run BidBharo:</p>
            <ul>
              <li>Cloud hosting and storage providers, where your files are kept.</li>
              <li>AI model providers, which receive the text of a document only to produce the summary, check or answer you asked for.</li>
              <li>Razorpay, for payments.</li>
              <li>Brevo, to send emails such as sign-in codes.</li>
              <li>Google, if you choose to sign in with Google.</li>
            </ul>
            <p>We may disclose data when Indian law requires it.</p>
          </>
        ),
      },
      {
        h: 'How we protect it',
        body: (
          <p>
            Files and data are encrypted in transit and at rest. Each company’s documents are kept separate and are visible only to users of that company’s account.
          </p>
        ),
      },
      {
        h: 'How long we keep it',
        body: (
          <ul>
            <li>Your documents and tender results stay while your account is open, until you delete them.</li>
            <li>A tender you upload for the free read without an account is deleted after 30 days, unless you sign up and keep it.</li>
            <li>When you delete a document or your account, we delete the data from our systems. Copies in backups are removed as those backups expire.</li>
            <li>Invoices and payment records are kept for as long as Indian tax and accounting law requires, even after you close your account.</li>
            <li>After you delete your account we keep, for one year, a code made from your email that cannot be turned back into it, so that the welcome credits are given once.</li>
          </ul>
        ),
      },
      {
        h: 'Your rights',
        body: (
          <>
            <p>Under the DPDP Act you can:</p>
            <ul>
              <li>ask for a summary of the personal data we hold about you;</li>
              <li>correct or update it;</li>
              <li>ask us to delete it, or withdraw consent you gave earlier;</li>
              <li>nominate someone to act for you if you die or can’t act yourself;</li>
              <li>raise a grievance with us.</li>
            </ul>
            <p>
              In the app you can delete documents, and under Settings download your data or delete your account. For anything else, email <Email subject="Data request" /> from the email address on your account.
            </p>
          </>
        ),
      },
      {
        h: 'Grievances',
        body: (
          <p>
            Write to our grievance {L.grievanceOfficer ? <>officer, {L.grievanceOfficer.name}, at <a href={`mailto:${L.grievanceOfficer.email}?subject=Grievance`}>{L.grievanceOfficer.email}</a></> : <>contact at <Email subject="Grievance" /></>} with “Grievance” in the subject. If you are not satisfied with our reply, you can complain to the Data Protection Board of India.
          </p>
        ),
      },
      {
        h: 'Children',
        body: <p>BidBharo is a business service for people aged 18 and over. We don’t knowingly collect data from children.</p>,
      },
      {
        h: 'Changes to this policy',
        body: <p>If we change this policy in a way that matters, we’ll email account holders before the change takes effect.</p>,
      },
    ],
  },

  terms: {
    title: 'Terms and conditions',
    intro: 'These terms apply when you use BidBharo. By creating an account or using the service, you agree to them.',
    sections: [
      {
        h: 'The service',
        body: (
          <p>
            BidBharo reads tender documents you upload or choose, gives you a summary, checks your eligibility against the information and documents you provide, answers questions about the tender, and helps prepare your tender submission documents. It is for individuals, MSEs and companies that bid on government and private tenders.
          </p>
        ),
      },
      {
        h: 'The eligibility check is preliminary',
        body: (
          <p>
            The eligibility check is a preliminary assessment, based on the tender documents and on the information and documents you give us. It can be wrong or incomplete. Final eligibility and acceptance are always decided by the tendering authority. Every result shows the page and clause it came from so you can check it.
          </p>
        ),
      },
      {
        h: 'Your responsibilities',
        body: (
          <ul>
            <li>Review every document BidBharo prepares, including declarations, annexures, financial figures and letterhead pages. Correct anything that is wrong before you submit a bid on any portal.</li>
            <li>Upload only genuine company records, and only tender documents you are allowed to use.</li>
            <li>Keep your sign-in details private. You are responsible for what is done from your account.</li>
            <li>Don’t misuse the service: no attempts to break it, overload it, or access other companies’ data.</li>
          </ul>
        ),
      },
      {
        h: 'Credits and payment',
        body: (
          <ul>
            <li>Paid steps cost credits at the prices published on the <Link to="/pricing">pricing page</Link>. Each button shows its price before you click.</li>
            <li>Credit packs are valid for the period shown when you buy them. Unused credits expire after that period.</li>
            <li>All prices are shown in INR. You get an invoice for each purchase.</li>
            <li>Refunds follow our <Link to="/refunds">refund policy</Link>.</li>
          </ul>
        ),
      },
      {
        h: 'Limits of our liability',
        body: (
          <p>
            BidBharo is a tool to help you prepare. We are not responsible for a bid being rejected, a contract not being awarded, or losses from relying on a result you did not check against the tender. Where the law allows, our total liability to you is limited to the amount you paid us in the 12 months before the claim.
          </p>
        ),
      },
      {
        h: 'Suspension and closing your account',
        body: (
          <p>
            You can delete your account any time under Settings, or by writing to <Email subject="Close my account" />. Credits you have not used end with it. We may suspend an account that breaks these terms, after telling you why where we can.
          </p>
        ),
      },
      ...(L.jurisdictionCity
        ? [{ h: 'Governing law', body: <p>These terms follow the laws of India. Courts in {L.jurisdictionCity} have jurisdiction.</p> }]
        : []),
      {
        h: 'Law',
        body: <p>These terms are governed by the laws of India.</p>,
      },
      {
        h: 'Contact',
        body: <p>For billing, support or legal notices, email <Email /> or see the <Link to="/contact">contact page</Link>.</p>,
      },
    ],
  },

  refunds: {
    title: 'Refund policy',
    intro: 'How credits come back to you, and when a payment can be refunded.',
    sections: [
      {
        h: 'Automatic credit refunds',
        body: (
          <p>
            If BidBharo can’t read a document you paid to process, for example because it has no readable text, the credits for that step come back to your account automatically. You don’t need to ask.
          </p>
        ),
      },
      {
        h: 'Purchased credits',
        body: (
          <p>
            Credits you buy are not refundable and can’t be exchanged for money, including credits you have not used yet or that have expired.
          </p>
        ),
      },
      {
        h: 'Duplicate or failed payments',
        body: (
          <>
            <p>
              If you were charged twice for the same purchase, or money left your account but no credits were added, we refund the payment. Write to us within 7 days of the payment.
            </p>
            <p>
              Approved refunds go back to the original payment method through Razorpay. Your bank may take 5 to 7 working days to show the money.
            </p>
          </>
        ),
      },
      {
        h: 'How to ask',
        body: (
          <p>
            Email <Email subject="Refund request" /> from your account email. Include the payment ID from your receipt or bank statement, the date and the amount.
          </p>
        ),
      },
    ],
  },
};

function Contact() {
  return (
    <div className="pub-wrap pub-page pub-narrow">
      <header className="pub-page-head">
        <h1>Contact</h1>
        <p className="pub-lead">Questions about a tender, your account or a payment? Write to us.</p>
      </header>
      <dl className="panel panel-pad pub-contact">
        <div>
          <dt><Mail aria-hidden="true" />Email</dt>
          <dd><Email /></dd>
        </div>
        <div>
          <dt><Clock aria-hidden="true" />Support hours</dt>
          <dd>{SUPPORT_HOURS}</dd>
        </div>
        {L.phone && (
          <div>
            <dt><Phone aria-hidden="true" />Phone</dt>
            <dd><a href={`tel:${L.phone.replace(/\s+/g, '')}`}>{L.phone}</a></dd>
          </div>
        )}
        {L.entityName && (
          <div>
            <dt><Building2 aria-hidden="true" />Company</dt>
            <dd>{L.entityName}{L.cin && <span className="faint"> · CIN {L.cin}</span>}{L.gstin && <span className="faint"> · GSTIN {L.gstin}</span>}</dd>
          </div>
        )}
        {L.address && (
          <div>
            <dt><MapPin aria-hidden="true" />Address</dt>
            <dd>{L.address}</dd>
          </div>
        )}
      </dl>
      <div className="stack-sm pub-prose">
        <h2>To get a faster answer</h2>
        <ul>
          <li>Write from the email address on your BidBharo account.</li>
          <li>For a tender, include its name or tender ID.</li>
          <li>For a payment, include the payment ID, date and amount.</li>
          <li>For privacy or data requests, put “Data request” in the subject. See the <Link to="/privacy">privacy policy</Link>.</li>
        </ul>
      </div>
    </div>
  );
}

export default function Legal({ page = 'privacy' }) {
  const doc = PAGES[page];
  useTitle(doc ? doc.title : 'Contact');
  return (
    <PublicLayout>
      {doc ? (
        <article className="pub-wrap pub-page pub-narrow legal">
          <header className="pub-page-head">
            <h1>{doc.title}</h1>
            <p className="small faint">Last updated {UPDATED}</p>
            <p className="pub-lead">{doc.intro}</p>
          </header>
          {doc.sections.map((s) => (
            <section key={s.h} className="legal-section">
              <h2>{s.h}</h2>
              {s.body}
            </section>
          ))}
        </article>
      ) : (
        <Contact />
      )}
    </PublicLayout>
  );
}
