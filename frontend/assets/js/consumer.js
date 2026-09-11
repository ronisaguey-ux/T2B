let currentStep = 1;
    const totalSteps = 3;

    function updateView() {
      // Update progress bar
      const progress = (currentStep / totalSteps) * 100;
      document.getElementById('progress-fill').style.width = `${progress}%`;

      // Hide all steps, show current
      document.querySelectorAll('.form-step').forEach(step => {
        if(step.dataset.step == currentStep) {
          step.classList.remove('hidden');
          // small animation hook
          step.style.opacity = '0';
          setTimeout(() => { step.style.opacity = '1'; step.style.transition = 'opacity 0.3s ease-in'; }, 10);
        } else if (step.dataset.step) {
          step.classList.add('hidden');
        }
      });
    }

    function nextStep() {
      if (currentStep < totalSteps) {
        currentStep++;
        updateView();
      }
    }

    function prevStep() {
      if (currentStep > 1) {
        currentStep--;
        updateView();
      }
    }

    function submitForm() {
      // Hide progress bar and steps
      document.getElementById('progress-bar').classList.add('hidden');
      document.querySelectorAll('.form-step').forEach(step => step.classList.add('hidden'));
      
      // Show success
      const success = document.getElementById('success-state');
      success.classList.remove('hidden');
      success.style.opacity = '0';
      setTimeout(() => { success.style.opacity = '1'; success.style.transition = 'opacity 0.5s ease-in'; }, 50);
    }

    // Expose to window for inline onclick handlers in HTML
    if (typeof window !== 'undefined') {
      window.nextStep = nextStep;
      window.prevStep = prevStep;
      window.submitForm = submitForm;
    }