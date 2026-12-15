// How each profile field is shown: label, input type, choices, help text. Only generic facts live here;
// job-specific questions (coding-platform stats, ethnicity, years per skill, ...) are asked once on the
// Questions page and saved. Fields not listed here still appear as text inputs. Required fields come from
// the server (/api/profile/meta).

const YES_NO = ['Yes', 'No'];
export const COUNTRIES = ['India', 'United States', 'United Kingdom', 'Canada', 'Germany', 'Singapore', 'United Arab Emirates', 'Australia'];
export const STATES = ['Andhra Pradesh', 'Assam', 'Bihar', 'Delhi', 'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jharkhand', 'Karnataka',
  'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Odisha', 'Punjab', 'Rajasthan', 'Tamil Nadu', 'Telangana', 'Uttar Pradesh', 'Uttarakhand', 'West Bengal'];

export const SECTIONS = [
  { key: 'personal', title: 'Personal details', desc: 'Used for name, contact and link fields on every application.' },
  { key: 'address', title: 'Address' },
  { key: 'work_preferences', title: 'Work preferences', desc: 'Enter numbers only. The bot converts them to whatever a form asks for: LPA, per year or per month, days, weeks or months.' },
  { key: 'authorization', title: 'Work authorization' },
  { key: 'education', title: 'Education', list: true, itemTitle: (e) => e.school || 'New entry' },
  { key: 'experience', title: 'Experience', list: true, itemTitle: (e) => [e.title, e.company].filter(Boolean).join(' · ') || 'New entry' },
  { key: 'total_years_experience', optional: true, title: 'Experience totals', desc: 'For "How many years of experience" questions. Internships usually count as 0.' },
  { key: 'eeo', optional: true, title: 'Diversity questions', desc: 'Optional. "Prefer not to say" is always fine. Other questions of this kind are asked when a job needs them.' },
  { key: 'misc', optional: true, title: 'Other' },
];

export const FIELDS = {
  'personal.first_name': { label: 'First name' },
  'personal.middle_name': { label: 'Middle name' },
  'personal.last_name': { label: 'Last name' },
  'personal.full_name': { hidden: true },  // filled from first, middle and last name
  'personal.phone_country_code': { label: 'Country code', type: 'combo', options: ['+91', '+1', '+44', '+971', '+65'] },
  'personal.phone': { label: 'Phone number', type: 'tel' },
  'personal.personal_email': { label: 'Personal email', type: 'email' },
  'personal.linkedin': { label: 'LinkedIn URL', type: 'url' },
  'personal.github': { label: 'GitHub URL', type: 'url' },
  'personal.portfolio': { label: 'Portfolio URL', type: 'url' },

  'address.line1': { label: 'Address line', wide: true },
  'address.city': { label: 'City' },
  'address.state': { label: 'State', type: 'combo', options: STATES },
  'address.postal_code': { label: 'PIN / postal code' },
  'address.country': { label: 'Country', type: 'combo', options: COUNTRIES },

  'work_preferences.job_types': { label: 'Open to', type: 'multi', options: [['internship', 'Internship'], ['full_time', 'Full-time'], ['contract', 'Contract'], ['part_time', 'Part-time']] },
  'work_preferences.work_types': { label: 'Work mode', type: 'multi', options: [['onsite', 'On-site'], ['hybrid', 'Hybrid'], ['remote', 'Remote']] },
  'work_preferences.willing_to_relocate': { label: 'Willing to relocate?', type: 'select', options: YES_NO },
  'work_preferences.earliest_start_date': { label: 'Earliest start date', type: 'date' },
  'work_preferences.notice_period_days': { label: 'Notice period', type: 'number', unit: 'days', hint: 'enter 0 if you can join right away' },
  'work_preferences.expected_salary_min_lpa': { label: 'Expected CTC from', type: 'number', unit: 'LPA', hint: 'full-time; enter 0 to not share a figure' },
  'work_preferences.expected_salary_max_lpa': { label: 'Expected CTC up to', type: 'number', unit: 'LPA' },
  'work_preferences.salary_negotiable': { label: 'Salary is negotiable', type: 'bool' },
  'work_preferences.expected_stipend_per_month': { label: 'Expected stipend', type: 'number', unit: 'per month', hint: 'internships; 0 = as per company norms' },
  'work_preferences.current_pay_per_month': { label: 'Current salary / stipend', type: 'number', unit: 'per month', hint: 'enter 0 if you have none' },
  'work_preferences.currency': { label: 'Currency', type: 'select', options: ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD'] },

  'authorization.citizenship': { label: 'Citizenship', type: 'combo', options: ['Indian', 'American', 'British', 'Canadian'] },
  'authorization.authorized_to_work_in_india': { label: 'Authorized to work in India?', type: 'select', options: YES_NO },
  'authorization.needs_sponsorship_outside_india': { label: 'Need visa sponsorship outside India?', type: 'select', options: YES_NO },

  'education.school': { label: 'School / college', wide: true },
  'education.degree': { label: 'Degree' },
  'education.field': { label: 'Field of study' },
  'education.start': { label: 'Start year' },
  'education.end': { label: 'End / graduation year' },
  'education.grade': { label: 'Grade / CGPA' },
  'education.currently_studying': { label: 'Currently studying here', type: 'bool' },

  'experience.company': { label: 'Company' },
  'experience.title': { label: 'Job title' },
  'experience.start': { label: 'Start (YYYY-MM)', type: 'month' },
  'experience.end': { label: 'End', hint: '"present" if current' },
  'experience.location': { label: 'Location', type: 'combo', options: ['Remote', 'On-site', 'Hybrid'] },
  'experience.current': { label: 'I currently work here', type: 'bool' },

  'total_years_experience': { label: 'Total years of professional experience', type: 'number' },

  'eeo.gender': { label: 'Gender', type: 'select', options: ['Male', 'Female', 'Non-binary', 'Prefer not to say'] },
  'eeo.disability': { label: 'Disability', type: 'select', options: ['Yes', 'No', 'Prefer not to say'] },

  'misc.how_did_you_hear': { label: 'How did you hear about us?', type: 'combo', options: ['LinkedIn', 'Company website', 'Referral', 'Job board'] },
  'misc.languages': { label: 'Languages', type: 'list', hint: 'one per line, e.g. English (Professional)' },
  'misc.willing_to_take_assessment': { label: 'Willing to take assessments?', type: 'select', options: YES_NO },
};
