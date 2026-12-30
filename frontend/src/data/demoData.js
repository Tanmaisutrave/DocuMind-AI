/**
 * TEMPORARY DEMO DATA FOR UI PREVIEW ONLY.
 * Replace these fixtures with live backend API calls once endpoints are active.
 */

export const DEMO_USER = {
  name: "Tanmai Sutrave",
  firstName: "Tanmai",
  initials: "TS",
  email: "tanmai@docusense.ai",
  role: "AI Researcher",
  workspace: "Personal Research Lab",
  joinedDate: "August 2026",
};

export const DEMO_STATS = [
  {
    id: "documents",
    label: "Documents",
    value: "12",
    subtitle: "+3 uploaded this week",
    trend: "+18%",
  },
  {
    id: "pages",
    label: "Pages Processed",
    value: "4.8k",
    subtitle: "Indexed in FAISS vector store",
    trend: "100% indexed",
  },
  {
    id: "questions",
    label: "Questions Asked",
    value: "48",
    subtitle: "Grounded Gemini citations",
    trend: "98% cited",
  },
];

export const DEMO_COLLECTIONS = [
  {
    id: "col-ml",
    name: "Machine Learning Core",
    description: "Foundational textbooks, lecture notes, and neural architecture guides.",
    documentCount: 4,
    totalPages: 842,
    updatedAt: "2h ago",
    accent: "#164E3D",
  },
  {
    id: "col-ds",
    name: "Data Science & Analytics",
    description: "Statistical modeling handbooks, feature engineering, and evaluation metrics.",
    documentCount: 3,
    totalPages: 690,
    updatedAt: "1 day ago",
    accent: "#C99B62",
  },
  {
    id: "col-papers",
    name: "RAG & LLM Research",
    description: "Dense retrieval, vector indexing, and grounded generation research papers.",
    documentCount: 5,
    totalPages: 512,
    updatedAt: "3 days ago",
    accent: "#2B6A56",
  },
];

export const DEMO_DOCUMENTS = [
  {
    id: "doc-ml-notes",
    title: "Machine Learning Notes.pdf",
    pages: 248,
    size: "6.4 MB",
    uploadedAt: "2h ago",
    collectionId: "col-ml",
    collectionName: "Machine Learning Core",
    status: "Indexed",
    description:
      "Comprehensive course notes covering supervised learning, feature extraction, and neural network architectures.",
    samplePages: [
      {
        page: 1,
        heading: "Machine Learning — An Introduction",
        body: "Machine Learning is a branch of Artificial Intelligence that allows systems to learn patterns from empirical data and improve without being explicitly programmed.",
      },
      {
        page: 3,
        heading: "1.2 Feature Extraction & Representation",
        body: "A novel approach to automated feature extraction yields an observed 15% improvement in classification accuracy across noisy benchmark datasets.",
      },
      {
        page: 7,
        heading: "2.1 Scaling to Large Datasets",
        body: "Deep learning models achieve state-of-the-art generalization when paired with mini-batch normalization and structured data augmentation on large corpora.",
      },
      {
        page: 12,
        heading: "3.4 Practical Applications",
        body: "Applications include computer vision, semantic document retrieval, medical triage assistants, and real-time anomaly detection.",
      },
    ],
  },
  {
    id: "doc-ds-handbook",
    title: "Data Science Handbook.pdf",
    pages: 420,
    size: "11.2 MB",
    uploadedAt: "1 day ago",
    collectionId: "col-ds",
    collectionName: "Data Science & Analytics",
    status: "Indexed",
    description:
      "Practical handbook covering exploratory data analysis, statistical visualization, and end-to-end ML pipelines.",
    samplePages: [
      {
        page: 1,
        heading: "Data Science Foundations",
        body: "Modern data science integrates statistical inference, reproducible computation, and domain storytelling into verifiable workflows.",
      },
      {
        page: 18,
        heading: "Vector Spaces & Similarity",
        body: "Cosine similarity and inner-product search enable rapid semantic matching over high-dimensional dense embeddings.",
      },
    ],
  },
  {
    id: "doc-project-report",
    title: "Project Report.pdf",
    pages: 120,
    size: "3.8 MB",
    uploadedAt: "2 days ago",
    collectionId: "col-papers",
    collectionName: "RAG & LLM Research",
    status: "Indexed",
    description:
      "Quarterly architecture evaluation comparing hybrid retrieval strategies and citation faithfulness benchmarks.",
    samplePages: [
      {
        page: 1,
        heading: "Executive Architecture Review",
        body: "Combining FAISS dense retrieval with page-level metadata anchoring cuts unsupported claims significantly across multi-document queries.",
      },
    ],
  },
  {
    id: "doc-research-paper",
    title: "Research Paper.pdf",
    pages: 360,
    size: "8.9 MB",
    uploadedAt: "3 days ago",
    collectionId: "col-papers",
    collectionName: "RAG & LLM Research",
    status: "Indexed",
    description:
      "Empirical evaluation of chunk overlap, embedding dimensionality, and grounded prompt templates.",
    samplePages: [
      {
        page: 1,
        heading: "Abstract — Grounded Document Intelligence",
        body: "We evaluate retrieval-augmented pipelines across technical manuals, legal filings, and multi-chapter academic textbooks.",
      },
    ],
  },
];

export const DEMO_CONVERSATIONS = [
  {
    id: "chat-1",
    title: "Key findings from Machine Learning Notes",
    documentId: "doc-ml-notes",
    documentTitle: "Machine Learning Notes.pdf",
    updatedAt: "Today, 10:24 AM",
    messageCount: 4,
    preview:
      "Improved model accuracy by 15%, better performance on large datasets, and novel feature extraction...",
  },
  {
    id: "chat-2",
    title: "Vector similarity & evaluation metrics",
    documentId: "doc-ds-handbook",
    documentTitle: "Data Science Handbook.pdf",
    updatedAt: "Yesterday, 4:15 PM",
    messageCount: 6,
    preview:
      "Cosine similarity normalizes vector magnitude so relevance compares semantic direction...",
  },
  {
    id: "chat-3",
    title: "Citation faithfulness benchmarks",
    documentId: "doc-project-report",
    documentTitle: "Project Report.pdf",
    updatedAt: "2 days ago",
    messageCount: 3,
    preview:
      "Page-level metadata anchoring keeps every generated claim verifiable against the source PDF...",
  },
];

export const DEMO_CHAT_MESSAGES = [
  {
    id: "msg-1",
    role: "user",
    timestamp: "10:23 AM",
    content: "What are the key findings of this research paper?",
  },
  {
    id: "msg-2",
    role: "assistant",
    timestamp: "10:24 AM",
    content:
      "The key findings highlighted in Machine Learning Notes.pdf include:\n• Improved model accuracy by 15% using automated feature extraction\n• Stronger generalization performance on large datasets\n• Practical applications spanning computer vision and semantic retrieval",
    citations: [
      {
        id: "cit-1",
        documentId: "doc-ml-notes",
        documentTitle: "Machine Learning Notes.pdf",
        page: 3,
        snippet:
          "A novel approach to automated feature extraction yields an observed 15% improvement in classification accuracy...",
      },
      {
        id: "cit-2",
        documentId: "doc-ml-notes",
        documentTitle: "Machine Learning Notes.pdf",
        page: 7,
        snippet:
          "Deep learning models achieve state-of-the-art generalization when paired with structured augmentation on large datasets...",
      },
      {
        id: "cit-3",
        documentId: "doc-ml-notes",
        documentTitle: "Machine Learning Notes.pdf",
        page: 12,
        snippet:
          "Applications include computer vision, semantic document retrieval, and real-time anomaly detection...",
      },
    ],
  },
];

export const DEMO_SUMMARIES = {
  "doc-ml-notes": {
    summary:
      "This comprehensive guide introduces core machine learning paradigms, detailing supervised learning pipelines, automated feature extraction, and large-scale deep learning architectures with real-world case studies.",
    keyTakeaways: [
      "Automated feature extraction improved benchmark accuracy by 15%.",
      "Mini-batch normalization stabilizes training across large, heterogeneous datasets.",
      "Vector representations bridge classical ML pipelines with modern semantic retrieval.",
    ],
    topics: [
      "Supervised Learning",
      "Feature Extraction",
      "Deep Neural Networks",
      "Generalization",
      "Computer Vision",
    ],
    suggestedQuestions: [
      "Summarize the feature extraction methodology on Page 3.",
      "How does dataset scale affect generalization in Chapter 2?",
      "Which real-world applications are compared in Section 3.4?",
    ],
  },
  "doc-ds-handbook": {
    summary:
      "This comprehensive handbook covers the fundamentals of data science, including exploratory analysis, statistical visualization, similarity search, and production ML evaluation.",
    keyTakeaways: [
      "Overview of end-to-end data science concepts and lifecycle governance.",
      "Practical examples comparing Euclidean distance and cosine similarity.",
      "Advanced evaluation techniques for imbalanced and high-dimensional datasets.",
    ],
    topics: [
      "Exploratory Data Analysis",
      "Data Visualization",
      "Vector Similarity",
      "Model Evaluation",
      "Feature Pipelines",
    ],
    suggestedQuestions: [
      "When should cosine similarity be preferred over L2 distance?",
      "What validation checks prevent data leakage in preprocessing?",
    ],
  },
};
