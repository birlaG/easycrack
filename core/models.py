from django.conf import settings
from datetime import timedelta
from django.db import models

STATUS = [("pending", "Pending"), ("processing", "Processing"), ("done", "Done"), ("failed", "Failed")]


class Exam(models.Model):
    name = models.CharField(max_length=150, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    language = models.CharField(max_length=40, default="English",
                                help_text="Language for explanations, e.g. English, Hindi, Hinglish")
    active = models.BooleanField(default=True)
    price = models.PositiveIntegerField("Price in ₹ (one time)", default=0, help_text="0 = the whole exam is free")
    free_questions = models.PositiveIntegerField("Free questions", default=5,
                                                 help_text="How many questions a student can try before paying")
    syllabus = models.FileField(upload_to="syllabus/", blank=True,
                                help_text="PDF, image, DOCX or TXT. Topics are read from it.")
    syllabus_text = models.TextField("Or paste the syllabus", blank=True)
    syllabus_status = models.CharField(max_length=12, choices=[
        ("", "-"), ("processing", "Processing"), ("done", "Done"), ("failed", "Failed")], blank=True, editable=False)
    syllabus_error = models.TextField(blank=True, editable=False)

    def __str__(self):
        return self.name


class Material(models.Model):
    """Study content the AI reads from."""
    KINDS = [(k, k.title()) for k in ("notes", "book", "article", "notebook", "syllabus")]
    exams = models.ManyToManyField(Exam, blank=True, related_name="materials")
    all_exams = models.BooleanField("Use for every exam", default=False)
    kind = models.CharField(max_length=20, choices=KINDS, default="notes")
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to="materials/", blank=True,
                            help_text="PDF, DOCX, TXT, MD, JPG or PNG (photos of notebooks are fine)")
    pasted_text = models.TextField(blank=True, help_text="Or paste article text here")
    source_url = models.URLField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default="pending")
    error = models.TextField(blank=True)

    def __str__(self):
        return self.title


class Chunk(models.Model):
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="chunks")
    page = models.PositiveIntegerField(default=1)
    text = models.TextField()


class Paper(models.Model):
    exams = models.ManyToManyField(Exam, blank=True, related_name="papers",
                                   help_text="One paper can be in many exams. Questions and notes are shared.")
    language = models.CharField(max_length=40, blank=True,
                                help_text="Language of the notes. Empty = language of its first exam")
    title = models.CharField(max_length=200)
    year = models.PositiveIntegerField()
    file = models.FileField(upload_to="papers/", blank=True, help_text="PDF, image or TXT")
    answer_key = models.TextField(blank=True, help_text="Official key, e.g.  1-B, 2-D, 3-A")
    status = models.CharField(max_length=12, choices=STATUS, default="pending")
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-year", "title"]

    def __str__(self):
        return f"{self.title} ({self.year})"

    @property
    def exam_names(self):
        return ", ".join(e.name for e in self.exams.all()) or "General"

    @property
    def note_language(self):
        first = min(self.exams.all(), key=lambda e: e.pk, default=None)
        return self.language or (first.language if first else "English")


class Topic(models.Model):
    """One line of an exam's syllabus."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="topics")
    subject = models.CharField(max_length=120, blank=True)
    name = models.CharField(max_length=200)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        unique_together = [("exam", "subject", "name")]

    def __str__(self):
        return f"{self.name} ({self.exam})"


class Question(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="questions")
    number = models.PositiveIntegerField()
    text = models.TextField()
    image = models.FileField(upload_to="figures/", blank=True,
                             help_text="Diagram, if the question needs one")
    options = models.JSONField(default=list, help_text='[{"label": "A", "text": "..."}]')
    correct = models.CharField(max_length=1, blank=True)
    official = models.BooleanField(default=False, help_text="Answer came from the official key")
    review_note = models.TextField(blank=True)
    topic = models.CharField(max_length=120, blank=True)
    keywords = models.JSONField(default=list, blank=True)
    published = models.BooleanField(default=False)
    topics = models.ManyToManyField(Topic, blank=True, related_name="questions",
                                    help_text="Syllabus topics, per exam")

    class Meta:
        ordering = ["number"]
        unique_together = [("paper", "number")]

    def __str__(self):
        return f"{self.paper} Q{self.number}"


class Insight(models.Model):
    """Everything shown behind 'Show all related'. Generated once, reused by all students."""
    question = models.OneToOneField(Question, on_delete=models.CASCADE, related_name="insight")
    data = models.JSONField(default=dict)
    status = models.CharField(max_length=12, choices=STATUS, default="pending")
    error = models.TextField(blank=True)
    checked = models.JSONField(default=list, blank=True, editable=False)  # material ids already merged
    model = models.CharField("Written by", max_length=100, blank=True, editable=False)


class Concept(models.Model):
    key = models.CharField(max_length=200, unique=True)
    name = models.CharField(max_length=200)

    def __str__(self):
        return self.name


class Tag(models.Model):
    """Which questions touched which concept: the basis of 'previously asked in'."""
    ROLES = [("answer", "was the answer"), ("tested", "was tested"), ("option", "appeared as an option")]
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="tags")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="tags")
    role = models.CharField(max_length=10, choices=ROLES)

    class Meta:
        unique_together = [("question", "concept")]


class Attempt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    chosen = models.CharField(max_length=1)
    is_correct = models.BooleanField()
    at = models.DateTimeField(auto_now_add=True)


class Addition(models.Model):
    """Extra material a doubt added to a question's note. Shown to every student when live."""
    STATES = [("live", "Live"), ("pending", "Waiting for approval"), ("hidden", "Hidden")]
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="additions")
    title = models.CharField(max_length=200)
    blocks = models.JSONField(default=list)
    material = models.ForeignKey(Material, null=True, blank=True, editable=False, on_delete=models.SET_NULL,
                                 help_text="Set when it came from new material, empty for a doubt")
    model = models.CharField("Written by", max_length=100, blank=True, editable=False)
    status = models.CharField(max_length=8, choices=STATES, default="pending")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]

    def __str__(self):
        return self.title


class Doubt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    ask = models.TextField()
    reply = models.TextField(blank=True)
    reusable = models.BooleanField(default=False)  # may answer the same doubt from others
    cached = models.BooleanField(default=False)    # answered without calling the AI
    at = models.DateTimeField(auto_now_add=True)


class Order(models.Model):
    """One-time payment that unlocks one exam for good."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="orders")
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="orders")
    amount = models.PositiveIntegerField("Amount in paise")
    razorpay_order_id = models.CharField(max_length=60, unique=True)
    payment_id = models.CharField(max_length=60, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False, help_text="Refunded or cancelled: access removed")

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.user} {self.exam} {self.razorpay_order_id}"


class FreeUse(models.Model):
    """A free question a student has used up. It stays open to them afterwards."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)

    class Meta:
        unique_together = [("user", "exam", "question")]


class Device(models.Model):
    """The one login currently allowed for an account."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    token = models.CharField(max_length=64)
    since = models.DateTimeField(auto_now=True)


class Bookmark(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "question")]
        ordering = ["-at"]


class MockTest(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    question_ids = models.JSONField(default=list)
    answers = models.JSONField(default=dict)  # {question id: "A"}
    minutes = models.PositiveIntegerField()
    negative = models.FloatField(default=0)  # marks cut per wrong answer
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    correct = models.PositiveIntegerField(default=0)
    wrong = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-started"]

    @property
    def deadline(self):
        return self.started + timedelta(minutes=self.minutes)

    @property
    def score(self):
        return round(self.correct - self.wrong * self.negative, 2)


class Review(models.Model):
    """A question a student got wrong, coming back at growing gaps."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    step = models.PositiveIntegerField(default=0)
    due = models.DateField()

    class Meta:
        unique_together = [("user", "question")]
        ordering = ["due"]


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    mobile = models.CharField(max_length=10, unique=True, help_text="10 digits, verified by OTP")
    name = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    target_exam = models.ForeignKey(Exam, null=True, blank=True, on_delete=models.SET_NULL)

    def __str__(self):
        return f"{self.name or 'Student'} ({self.mobile})"


class Otp(models.Model):
    mobile = models.CharField(max_length=10, db_index=True)
    code_hash = models.CharField(max_length=64)
    ip = models.CharField(max_length=45, blank=True)
    tries = models.PositiveIntegerField(default=0)
    used = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
