// Product name and the maker's contact details, shown on the Help page and in footers.
import { icons } from '../components/icons.js';

export const SITE = {
  name: 'AutoApply',
  tagline: 'Job applications, sent for you every day',
  maker: 'Nitin Kumar',
  contactEmail: 'nitbit710@gmail.com',
  linkedin: 'https://linkedin.com/in/nitbit07',
  github: 'https://github.com/nitin-code6',
};

const item = (href, icon, label, value, external = true) => `
  <a class="contact-item" href="${href}"${external ? ' target="_blank" rel="noopener"' : ''}>
    <span class="ci-icon">${icon}</span><span class="ci-text"><b>${label}</b><span>${value}</span></span>
    <span class="ci-go">${icons.external}</span></a>`;

// Email and LinkedIn as rows, the same as on the public pages.
export const contactList = () => `<div class="contact-list">
  ${item(`mailto:${SITE.contactEmail}?subject=${encodeURIComponent(SITE.name + ' support')}`, icons.mail, 'Email', SITE.contactEmail, false)}
  ${item(SITE.linkedin, icons.linkedin, 'LinkedIn', SITE.maker)}
</div>`;
