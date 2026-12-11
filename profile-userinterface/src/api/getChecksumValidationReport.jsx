import axios from "axios";
import {SUBMISSIONS_API} from "../settings";
import getToken from "./utils/getToken.jsx";

const getChecksumValidationReport = async (brokerSubmissionId) => {
    const url = `${SUBMISSIONS_API}${brokerSubmissionId}/validations/checksum/`;
    try {
        const response = await axios.get(url, {
            headers: {
                Authorization: `Token ${getToken()}`,
            },
        });

        return response.data;
    } catch (error) {
        console.error("Error retrieving checksum validation report:", error);
        throw error;
    }
};

export default getChecksumValidationReport;
