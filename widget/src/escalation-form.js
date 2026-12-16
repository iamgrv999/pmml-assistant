import { t } from './i18n.js';

export function createEscalationForm(container, callbacks) {
  const form = document.createElement('form');
  form.className = 'pmml-chatbot-escalation-form';

  const title = document.createElement('h3');
  title.textContent = t('escalation.title');
  form.appendChild(title);

  const desc = document.createElement('p');
  desc.textContent = t('escalation.description');
  form.appendChild(desc);

  // Subject
  const subjectLabel = document.createElement('label');
  subjectLabel.textContent = t('escalation.subject');
  const subjectInput = document.createElement('input');
  subjectInput.type = 'text';
  subjectInput.name = 'subject';
  subjectInput.id = 'pmml-chatbot-escalation-subject';
  subjectLabel.htmlFor = subjectInput.id;
  subjectInput.required = true;
  subjectInput.placeholder = t('escalation.subjectPlaceholder');
  subjectLabel.appendChild(subjectInput);
  form.appendChild(subjectLabel);

  // Category
  const categoryLabel = document.createElement('label');
  categoryLabel.textContent = t('escalation.category');
  const categorySelect = document.createElement('select');
  categorySelect.name = 'category';
  categorySelect.id = 'pmml-chatbot-escalation-category';
  categoryLabel.htmlFor = categorySelect.id;
  const defaultOption = document.createElement('option');
  defaultOption.value = '';
  defaultOption.textContent = t('escalation.selectCategory');
  categorySelect.appendChild(defaultOption);
  
  const categories = t('categories', { returnObjects: true }) || [];
  categories.forEach(cat => {
    const opt = document.createElement('option');
    opt.value = cat;
    opt.textContent = cat;
    categorySelect.appendChild(opt);
  });
  categoryLabel.appendChild(categorySelect);
  form.appendChild(categoryLabel);

  // Description
  const descLabel = document.createElement('label');
  descLabel.textContent = t('escalation.yourQuestion');
  const descInput = document.createElement('textarea');
  descInput.name = 'description';
  descInput.id = 'pmml-chatbot-escalation-description';
  descLabel.htmlFor = descInput.id;
  descInput.required = true;
  descInput.placeholder = t('escalation.questionPlaceholder');
  descLabel.appendChild(descInput);
  form.appendChild(descLabel);

  // Email
  const emailLabel = document.createElement('label');
  emailLabel.textContent = t('escalation.email');
  const emailInput = document.createElement('input');
  emailInput.type = 'email';
  emailInput.name = 'email';
  emailInput.id = 'pmml-chatbot-escalation-email';
  emailLabel.htmlFor = emailInput.id;
  emailInput.placeholder = t('escalation.emailPlaceholder');
  emailLabel.appendChild(emailInput);
  form.appendChild(emailLabel);

  // Phone
  const phoneLabel = document.createElement('label');
  phoneLabel.textContent = t('escalation.phone');
  const phoneInput = document.createElement('input');
  phoneInput.type = 'tel';
  phoneInput.name = 'phone';
  phoneInput.id = 'pmml-chatbot-escalation-phone';
  phoneLabel.htmlFor = phoneInput.id;
  phoneInput.placeholder = t('escalation.phonePlaceholder');
  phoneLabel.appendChild(phoneInput);
  form.appendChild(phoneLabel);

  // Include Transcript
  const transcriptLabel = document.createElement('label');
  transcriptLabel.className = 'pmml-chatbot-checkbox-label';
  const transcriptInput = document.createElement('input');
  transcriptInput.type = 'checkbox';
  transcriptInput.name = 'includeTranscript';
  transcriptInput.checked = true;
  const transcriptText = document.createTextNode(' ' + t('escalation.includeTranscript'));
  transcriptLabel.appendChild(transcriptInput);
  transcriptLabel.appendChild(transcriptText);
  form.appendChild(transcriptLabel);

  // Consent
  const consentLabel = document.createElement('label');
  consentLabel.className = 'pmml-chatbot-checkbox-label';
  const consentInput = document.createElement('input');
  consentInput.type = 'checkbox';
  consentInput.name = 'consent';
  consentInput.required = true;
  const consentText = document.createTextNode(' ' + t('escalation.consent'));
  consentLabel.appendChild(consentInput);
  consentLabel.appendChild(consentText);
  form.appendChild(consentLabel);

  // Error message container
  const errorMsg = document.createElement('div');
  errorMsg.className = 'pmml-chatbot-error';
  errorMsg.style.display = 'none';
  form.appendChild(errorMsg);

  // Buttons
  const btnContainer = document.createElement('div');
  btnContainer.className = 'pmml-chatbot-buttons';
  
  const submitBtn = document.createElement('button');
  submitBtn.type = 'submit';
  submitBtn.textContent = t('escalation.submit');
  submitBtn.className = 'pmml-chatbot-btn-primary';
  
  const cancelBtn = document.createElement('button');
  cancelBtn.type = 'button';
  cancelBtn.textContent = t('escalation.cancel');
  cancelBtn.className = 'pmml-chatbot-btn-secondary';
  cancelBtn.onclick = () => callbacks.onCancel();
  
  btnContainer.appendChild(cancelBtn);
  btnContainer.appendChild(submitBtn);
  form.appendChild(btnContainer);

  let isSubmitting = false;

  form.onsubmit = async (e) => {
    e.preventDefault();
    if (isSubmitting) return;

    if (!emailInput.value && !phoneInput.value) {
      errorMsg.textContent = t('escalation.contactRequired');
      errorMsg.style.display = 'block';
      return;
    }
    
    if (!consentInput.checked) {
      errorMsg.textContent = t('escalation.consentRequired');
      errorMsg.style.display = 'block';
      return;
    }

    isSubmitting = true;
    submitBtn.disabled = true;
    submitBtn.textContent = t('escalation.submitting');
    errorMsg.style.display = 'none';

    const data = {
      subject: subjectInput.value,
      category: categorySelect.value,
      description: descInput.value,
      email: emailInput.value,
      phone: phoneInput.value,
      includeTranscript: transcriptInput.checked,
      consent: consentInput.checked
    };

    try {
      await callbacks.onSubmit(data);
    } catch (err) {
      errorMsg.textContent = t('escalation.error');
      errorMsg.style.display = 'block';
      isSubmitting = false;
      submitBtn.disabled = false;
      submitBtn.textContent = t('escalation.submit');
    }
  };

  container.appendChild(form);

  return {
    element: form,
    destroy: () => {
      form.remove();
    }
  };
}
